# Preflight operacional — no habilita cuentas reales

Ejecutar de manera offline desde el repositorio:

    python storage_preflight.py docs/storage-preflight.pending.json

La plantilla comprometida queda deliberadamente **bloqueada**. No contiene
credenciales, proveedor seleccionado, datos personales, tokens, rutas ni
URLs. El comando valida únicamente estructura, límites, correspondencia del
entorno y vigencia declarada de los registros; no examina evidencia externa,
no se conecta a una base, no ejecuta un respaldo/restauración y no modifica
el gate del servicio. Código 0 significa expediente completo **para revisión
manual**, no autorización ni verificación independiente. Cualquier error
o requisito pendiente devuelve 1 y nombres de bloqueos, sin valores del
manifiesto.

## Requisitos y evidencia que se debe aportar

Identificar el entorno autorizado con un identificador opaco; cada requisito
debe tener evidencia y revisión separadas, misma identidad de entorno, fecha
de observación y fecha límite de vigencia aprobada por el operador. No colocar
la evidencia sensible aquí. El operador guarda el expediente en un destino
restringido y aporta sólo identificadores opacos, revisa los artefactos
y su alcance. No reutilizar los ensayos del runner como evidencia de un
proveedor real.

| Requisito | Evidencia mínima |
|---|---|
| Persistencia | reinicio/reemplazo real en entorno previsto, totales y trazabilidad iguales |
| Destino independiente | pérdida o fallo simulado del host sin pérdida de copia externa; permisos de acceso |
| Cifrado y acceso | controles de cifrado en tránsito/reposo, roles mínimos y custodia de llaves |
| RPO | objetivo existente 3600 s, intervalo máximo 3600 s, pérdida de datos efectivamente medida en el entorno |
| RTO | objetivo por aprobar, tiempo medido desde inicio del incidente hasta servicio verificado |
| Retención | política acordada 30 días, prueba de expiración/borrado de copias y excepción autorizada si corresponde |
| Alertas | simulacro de error/falta de ejecución, destino y responsable de recepción, no sólo código de salida |
| Restauración | entorno de destino sin trabajadores, verificación de totales, auditoría, revocación de sesiones/códigos y cola |
| Operación | responsable y suplente, runbook, rollback, frecuencia de revisión y evidencia vigente |
| Legal | aprobación explícita del #37 en el entorno/alcance previsto y requisitos legales de privacidad |

No repetir la restauración ya aprobada del runner: #79 prueba purga de
credenciales/cola con rollback, #74 valida marcador, y #65 prueba volumen
y restauración sintética. Falta la prueba **en infraestructura autorizada**
y no se puede extrapolar el tiempo de laboratorio a RTO operacional.
El RTO permanece sin decisión; el código no asigna un objetivo nuevo.
El RPO y retención documentados no constituyen garantía de proveedor.

No hay configuración de producción seleccionada, contrato, remitente ni
alerta real; la demo pública continúa bloqueada a cuentas reales, y el
resultado de este script jamás cambia esa configuración.
