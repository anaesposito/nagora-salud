"""CSV export: account/period isolation and actual browser downloads."""
import asyncio
import csv
import os
from pathlib import Path
from uuid import uuid4

from playwright.async_api import async_playwright, expect

BASE = os.getenv("NAGORA_TEST_URL", "http://127.0.0.1:8000")
OUT = Path(os.getenv("NAGORA_SCREENSHOT_DIR", "artifacts/visual"))
OUT.mkdir(parents=True, exist_ok=True)


async def post(context, path, values):
    response = await context.request.post(BASE + "/api/" + path, headers={"Origin": BASE},
                                          data={"key": str(uuid4()), **values})
    assert response.ok, await response.text()


async def get_state(context, month):
    response = await context.request.get(BASE + "/api/state?month=" + month)
    assert response.ok
    return await response.json()


async def download(page, button, month):
    async with page.expect_download() as downloaded:
        await button.click()
    result = await downloaded.value
    assert result.suggested_filename == f"nagora-movimientos-{month}.csv"
    with open(await result.path(), encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file, delimiter=";"))


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.getenv("NAGORA_CHROMIUM_PATH") or None,
            headless=True,
        )
        first = await browser.new_context(viewport={"width": 375, "height": 812})
        second = await browser.new_context(viewport={"width": 1280, "height": 900})
        for context, name in [(first, "Ana ficticia"), (second, "Otra cuenta ficticia")]:
            await post(context, "register", {"name": name, "email": str(uuid4()) + "@example.test",
                                              "password": "Una clave de prueba larga"})
        # Explicit period independent of wall-clock; older income collected in target month.
        month = "2024-04"
        other_month = "2024-03"
        movement = dict(kind="income", source="Particular", amount="12500,01", day=other_month + "-01")
        await post(first, "movements", {**movement, "concept": '=SUM(1;2) "Prueba" áé'})
        ident = (await get_state(first, month))["records"][0]["id"]
        await post(first, f"movements/{ident}/settle", dict(amount="4000,01", day=month + "-01", reason="Pago"))
        await post(first, f"movements/{ident}/settle", dict(amount="0,01", day=month + "-02", reason="Descuento"))
        await post(first, "movements", dict(kind="expense", source="Alquiler", concept="Consultorio ficticio",
                                            amount="1500,00", day=month + "-03", paid=True, paid_day=month+"-03"))
        await post(first, "movements", {**movement, "amount": "12,34", "concept": "Únicamente marzo"})
        await post(first, "movements", {**movement, "day": month+"-04", "amount": "100,01", "concept": "Abril generado"})
        await post(second, "movements", {**movement, "day": month+"-05", "concept": "SOLO OTRA CUENTA"})
        a, b = await first.new_page(), await second.new_page()
        for page in [a, b]:
            await page.goto(BASE)
            await page.get_by_text("Más opciones", exact=True).click()
            await page.get_by_role("button", name="Reportes").click()
            await page.locator('input[name="month"]').fill(month)
            await expect(page.locator('input[name="month"]')).to_have_value(month)
            await page.locator('input[name="month"]').evaluate("(e) => e.dispatchEvent(new Event('change',{bubbles:true}))")
            await expect(page.get_by_role("button", name="Descargar CSV")).to_be_enabled()
        # Wait for the async month refresh by checking visible amounts in each account.
        await expect(a.locator(".cards")).to_contain_text("$2.500,01")
        await expect(b.locator(".cards")).to_contain_text("$12.500,01")
        button_a = a.get_by_role("button", name="Descargar CSV")
        rows_a = await download(a, button_a, month)
        rows_b = await download(b, b.get_by_role("button", name="Descargar CSV"), month)
        summaries = {r["Concepto o indicador"]: r["Importe ARS"] for r in rows_a if r["Tipo"] == "Resumen"}
        assert summaries == {
            "Cobrado en el mes": "4000,01", "Pagado en el mes": "1500,00",
            "Me queda según registros": "2500,01", "Resultado de mi actividad": "-1400,00",
            "Honorarios generados en el mes": "100,01", "Descuentos y ajustes del mes": "0,01",
            "Por cobrar (todos los meses)": "8612,34", "Retenciones registradas (todos los meses)": "0,00"
        }, summaries
        assert all(r["Mes"] == month for r in rows_a)
        assert sum(r["Tipo"] == "Cobro" for r in rows_a) == 1
        assert any(r["Concepto o indicador"] == "'=SUM(1;2) \"Prueba\" áé" for r in rows_a)
        assert "Únicamente marzo" not in str(rows_a)
        assert "SOLO OTRA CUENTA" not in str(rows_a)
        assert "SOLO OTRA CUENTA" in str(rows_b) and "Consultorio ficticio" not in str(rows_b)
        await expect(button_a).to_be_focused()
        assert await a.evaluate("document.documentElement.scrollWidth===innerWidth")
        await a.screenshot(path=OUT/"csv-mobile.png", full_page=True)
        await b.screenshot(path=OUT/"csv-desktop.png", full_page=True)
        # A stale cached report after server-side logout must not yield a download.
        downloads = []
        a.on("download", lambda item: downloads.append(item))
        await post(first, "logout", {})
        await button_a.click()
        await expect(a.get_by_role("heading", name="Ingresá a tu cuenta")).to_be_visible()
        assert not downloads
        await browser.close()
        print("CSV browser: monthly totals, exact centavos, UTF-8/formula guard, distinct accounts, stale logout and responsive screenshots OK")


if __name__ == "__main__":
    asyncio.run(main())
