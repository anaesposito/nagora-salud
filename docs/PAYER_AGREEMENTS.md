# #17 — vigencia, plazos y descuentos (base de persistencia; todavía no operativa)
El pagador conserva su identificador y sus movimientos actuales. Un convenio configura desde/hasta (inclusive; hasta puede quedar abierto), plazo esperado explícito de 0–730 días y descuentos opcionales: porcentaje exacto de 0–100% almacenado en puntos básicos, monto fijo en centavos. Sin tasa implícita (ni 30 días universales). No se calcula ni aplica ningún descuento automáticamente y no se modifica la conciliación manual; el descuento real sigue entrando una única vez al conciliar. No se retrocalcula el ledger.

El módulo valida acceso por cuenta y pagador, períodos válidos y no solapados (trigger SQLite), precisión de descuentos e historial administrativo de cambios. La migración es repetible y no altera el esquema existente. El módulo debe llamarse bajo la transacción de escritura del servidor.

## Resta completar antes de aceptar #17
- Integración HTTP autenticada de listar/crear/editar; errores recuperables y claves idempotentes. No exponer información de otras cuentas. No introducir plazos por defecto en formularios ni copiar el texto antiguo como si fuera una configuración verificada.
- En Convenios: una única acción principal, listado simple de vigencias y formulario con fecha desde/hasta, días y descuentos opcionales; historial/detalles secundarios. Explicar que no se descuentan automáticamente de ningún movimiento.
- Validar casos de alta/edición/persistencia por HTTP, concurrencia, CSRF, límite de cuenta y regresión de liquidaciones. Confirmar que representante del caso ficticio no confunde descuentos configurados con retención tributaria ni importe de dinero disponible.
- Evidencia visual móvil/escritorio y QA accesibilidad. No habilitar datos reales hasta #37 aprobado.
