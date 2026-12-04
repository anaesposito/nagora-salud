# Exportación de movimientos y saldos (P1, #10)

Desde **Más opciones → Reportes**, elegí el mes y pulsá **Descargar CSV**.
La descarga solicita de nuevo el estado autenticado de la cuenta; no puede
reutilizar datos de una sesión cerrada. Los importes del resumen son los mismos
que usa Nagora, no un cálculo financiero paralelo.

## Formato v1

Archivo `nagora-movimientos-AAAA-MM.csv`, codificación UTF-8 con BOM,
separador punto y coma, fin de fila CRLF. Columnas estables:
`Tipo;Mes;Concepto o indicador;Fecha;Estado;Importe ARS`.

- **Resumen:** cobrado y pagado en el mes, caja neta según registros, resultado
  de actividad, honorarios generados y descuentos del mes, con idénticas cifras
  a las pantallas. Los indicadores de cobros pendientes y retenciones
  acumuladas abarcan todos los meses y se identifican expresamente como tales.
- **Ingreso registrado / Gasto registrado:** movimientos cuya fecha pertenece
  al mes, con importe original y estado actual. Los anulados se identifican y
  no aportan a los totales.
- **Cobro / Pago de gasto / Descuento / Débito / Ajuste / Retención:** únicamente
  eventos efectivos fechados en el mes de movimientos no anulados; incluye
  pagos de prestaciones de otros meses, no duplica movimientos corregidos ni
  pagos revertidos.
- Una fila de resumen no es otro movimiento y un cobro no es otro ingreso
  generado. No debe sumarse indiscriminadamente toda la columna de importes.
- Fecha ISO AAAA-MM-DD. Pesos argentinos con dos decimales, coma decimal,
  sin separador de miles, usando aritmética entera de centavos.
  Si el agregado excede el rango de enteros exactos del cliente, la descarga
  se cancela antes de crear el archivo. Esta limitación preexistente del
  transporte JSON deberá resolverse antes de admitir ese rango de importes.
- Las celdas de texto se delimitan por comillas dobles y escapan las internas.
  Ante caracteres con riesgo de evaluación de fórmulas en hojas de cálculo,
  se antepone un apóstrofo para preservar la celda como texto.
- No se exportan identificadores internos, historial de correcciones,
  referencias, credenciales, datos de perfil, contactos ni notas. El concepto
  administrativo es el mismo visible para esta cuenta; no introducir datos
  clínicos allí.

No se agregan servicios ni datos nuevos ni se habilitan cuentas reales.
El archivo es generado localmente en el navegador y queda en el dispositivo
de quien descarga; el usuario debe conservarlo de forma segura.
