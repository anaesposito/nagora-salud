# #17 — vigencia, plazos y descuentos
El pagador conserva su identificador y sus movimientos actuales. Un convenio configura desde/hasta (inclusive; hasta puede quedar abierto), plazo esperado explícito de 0–730 días y descuentos opcionales: porcentaje exacto de 0–100% almacenado en puntos básicos, monto fijo en centavos. Sin tasa implícita ni plazo universal. Los plazos antiguos se muestran como informados sin vigencia: no son un convenio confirmado.

No se calcula ni aplica ningún descuento automáticamente y no se modifica la conciliación manual; el descuento real sigue entrando una única vez al conciliar. No se retrocalcula el ledger.

La migración es repetible. El módulo valida acceso por cuenta y pagador, períodos válidos y no solapados (trigger SQLite), precisión de descuentos e historial administrativo de cambios. Las operaciones HTTP usan la transacción inmediata, protección Origin existente y clave de idempotencia con fingerprint.

## Cómo probar (cuentas ficticias)
- En Convenios, desplegar «Ver convenios y plazos» de una entidad y «Agregar convenio». Fecha desde, plazo y fecha hasta opcional; descuentos quedan en detalle opcional. Guardar; comprobar estado vigente y plazo. Editar y recargar; caja, saldo pendiente y resultado no cambian.
- API: POST /api/payers/{payer}/agreements y POST /api/payers/{payer}/agreements/{agreement}/edit. Lectura de convenios mediante /api/state; el propietario de sesión determina la cuenta, no el cliente.
- Ejecutar `python -m unittest test_payer_agreements -v` para validación de dominio, HTTP, concurrencia, idempotencia y aislamiento.
- Ejecutar `NAGORA_QA_SCRIPT=tests/payer_agreement_browser.py python tests/run_visual_local.py` para recorrido 390/1280 px; requiere Playwright y Chromium. CI visual produce capturas.
- No habilitar datos reales hasta #37 aprobado. El alcance no contempla nomencladores, aranceles, topes, impuestos, automatización ni reglas por tipo de prestación.
