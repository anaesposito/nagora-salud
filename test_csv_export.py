"""The CSV formatter is tested against real HTTP snapshots, in two account sessions."""
import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import unittest

import test_app
from test_app import Client


class CSVExportTests(unittest.TestCase):
    # Reuse the existing isolated HTTP server setup without repeating its suite.
    setUp = test_app.NagoraTests.setUp
    tearDown = test_app.NagoraTests.tearDown
    state = test_app.NagoraTests.state
    movement = test_app.NagoraTests.movement
    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise RuntimeError("Node is required for CSV exactness tests")

    def csv(self, snapshot):
        source = (Path(__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        formatter = source[source.index("function monthlyCSV("):source.index("async function exportMonth(")]
        result = subprocess.run(
            ["node", "-e", formatter + "const fs=require('fs');process.stdout.write(monthlyCSV(JSON.parse(fs.readFileSync(0,'utf8'))));"],
            input=json.dumps(snapshot), text=True, encoding="utf-8", capture_output=True, check=True)
        self.assertTrue(result.stdout.startswith("\ufeff"))
        return list(csv.DictReader(io.StringIO(result.stdout.lstrip("\ufeff")),delimiter=";"))

    def test_csv_month_filter_exactness_isolation_and_formula_guard(self):
        month, old = "2024-04", "2024-03"
        record = self.movement(day=old+"-01",amount="12500,01",concept='=SUM(1;2) "Prueba" áé')
        self.client.call(f"/api/movements/{record}/settle",dict(amount="4000,01",day=month+"-01",reason="Pago"))
        self.client.call(f"/api/movements/{record}/settle",dict(amount="0,01",day=month+"-02",reason="Descuento"))
        self.movement(kind="expense",source="Alquiler",concept="Consultorio ficticio",
                      amount="1500,00",day=month+"-03",paid=True,paid_day=month+"-03")
        self.movement(day=old+"-03",amount="12,34",concept="Únicamente marzo")
        self.movement(day=month+"-04",amount="100,01",concept="Abril generado")
        other=Client(self.server)
        other.call("/api/register",dict(email="other@example.test",password="una clave larga",name="Otra cuenta"))
        other.call("/api/movements",dict(kind="income",source="Particular",concept="SOLO OTRA CUENTA",
                                        amount="123,45",day=month+"-05"))
        state=self.client.call("/api/state?month="+month)
        rows=self.csv(state)
        summaries={r["Concepto o indicador"]:r["Importe ARS"] for r in rows if r["Tipo"]=="Resumen"}
        self.assertEqual(summaries,{
            "Cobrado en el mes":"4000,01", "Pagado en el mes":"1500,00",
            "Me queda según registros":"2500,01", "Resultado de mi actividad":"-1400,00",
            "Honorarios generados en el mes":"100,01", "Descuentos y ajustes del mes":"0,01",
            "Por cobrar (todos los meses)":"8612,34", "Retenciones registradas (todos los meses)":"0,00"
        })
        self.assertTrue(all(r["Mes"]==month for r in rows))
        self.assertEqual(sum(r["Tipo"]=="Cobro" for r in rows),1)
        self.assertIn("'=SUM(1;2) \"Prueba\" áé",[r["Concepto o indicador"] for r in rows])
        self.assertNotIn("Únicamente marzo",str(rows))
        self.assertNotIn("SOLO OTRA CUENTA",str(rows))
        other_rows=self.csv(other.call("/api/state?month="+month))
        self.assertIn("SOLO OTRA CUENTA",str(other_rows))
        self.assertNotIn("Consultorio ficticio",str(other_rows))
        self.client.call("/api/logout",{})
        self.client.call("/api/state?month="+month,expected=401)

    def test_csv_fails_closed_if_total_exceeds_safe_integer_range(self):
        snapshot=self.client.call("/api/state")
        snapshot["totals"]["received"]=9007199254740992
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.csv(snapshot)
        self.assertIn("rango de exportación exacta",error.exception.stderr)

