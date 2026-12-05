# Operación y respuesta a incidentes

## Señales del entorno ficticio

Ejecutar `python ops_health.py ORIGEN` desde el supervisor. Usar el origen
HTTPS público o el origen HTTP de loopback para desarrollo. La sonda verifica
el bloqueo de cuentas y correo, y el rechazo sin sesión después de consultar
la base. No envía credenciales, no sigue redirecciones y no crea datos. Emitir
alertas con el identificador del entorno, hora, código de estado de la sonda y
SHA desplegado. El supervisor debe aplicar un plazo total de ejecución y
alertar también si la comprobación deja de ejecutarse.

| Señal | Primera acción |
|---|---|
| `http_unavailable` o `unexpected_config_response` | Revisar estado del proceso, TLS y proxy. Confirmar desde la red del supervisor. |
| `unexpected_gate` o `unexpected_auth_response` | Aislar el ingreso. Revisar el SHA y la configuración antes de reabrirlo. |
| `protected_path_unavailable` o `protected_path_error` | Confirmar la conexión de la aplicación a la base y la presencia del esquema. Correlacionar códigos técnicos y clase de error sin copiar datos de solicitudes. |
| Respaldo faltante, vencido o inválido | Verificar ejecución, cuota, permisos y claves. Preservar la última copia verificada y escalar al responsable. |

La sonda valida disponibilidad y contrato de autenticación anónima. Las
pruebas autenticadas, la integridad del ledger y el monitor de respaldos son
controles separados. Usar el monitor del formato correspondiente según
[respaldo y restauración](BACKUP_RESTORE.md) y
[PostgreSQL de QA](../POSTGRES_BACKUP_QA.md). Configurar destinatario,
responsable y suplente en el entorno autorizado.

## Recuperación y rollback

1. Registrar hora UTC, SHA, entorno y primera señal. Ante riesgo para los datos,
   preservar evidencias con acceso restringido. Suspender tráfico de escritura
   y despacho de recuperación mientras se comprueba integridad.
2. Si la base quedó intacta y el esquema admite el SHA anterior, comprobar esa
   compatibilidad en una copia ficticia y preparar el rollback del proceso. Si
   hay corrupción o el esquema es incompatible, conservar el original y
   restaurar en una base independiente, con el tráfico y despacho suspendidos.
3. Verificar la copia según el preflight. Comparar integridad, movimientos,
   saldos exactos, claves foráneas y trazabilidad. Revocar sesiones, códigos y
   órdenes de correo de la base restaurada antes de cambiar el tráfico.
4. Calcular pérdida de datos desde el último evento confirmado hasta el último
   evento recuperable. Medir tiempo desde el inicio del incidente hasta servicio
   verificado. Registrar ambos datos y conservar evidencia en el entorno de la
   prueba. Objetivo RPO 1 h, retención 30 días, objetivo RTO pendiente.
5. Reabrir primero para verificación ficticia, comprobar el gate, una operación
   idempotente y el monitor de respaldo. Mantener documentada la decisión del
   responsable y la evidencia. [Preflight](STORAGE_PREFLIGHT.md).

Los entornos de desarrollo y prueba usan bases propias desechables. La demo
usa SQLite con `NAGORA_DEMO_ONLY=1`. El entorno productivo queda pendiente
de selección. Para el ensayo autorizado, separar proxy HTTPS, proceso web
privado, base persistente, migrador, supervisor y destino independiente de
copias. Inyectar secretos por los mecanismos del entorno, con credenciales
distintas por servicio. El ingress debe restringir el acceso directo al
upstream, aplicar límites de conexión y cuerpo, quitar cabeceras reenviadas
del cliente y mantener `/api/config` y rutas autenticadas fuera de caché.
Verificar los límites bajo carga ficticia antes de decidir el tamaño y la
configuración definitivos. Gunicorn de QA usa su propia configuración
[loopback](WSGI_QA.md).

## PostgreSQL y acceso

Separar credenciales del proceso web, migrador, operador de restauración y
lector de respaldos. El proceso web no debe ser propietario, escalar roles
ni modificar esquema, auditoría o entradas históricas por fuera de las
operaciones autorizadas. Usar el rol reducido de QA como referencia para
los permisos y revisar también conexiones directas, expiración de
credenciales y el rol de la cola.

Evaluación de RLS: el runtime actual usa un rol compartido y verifica el
titular en consultas y claves compuestas. El inicio de sesión y las tareas
operativas requieren contextos distintos de una solicitud autenticada. Antes
de activar políticas, definir un contexto de cuenta por transacción, probar
que no sobrevive a su devolución al pool y verificar roles y rutas sin
contexto, incluyendo login, recuperación, migración, backups y restauración.
Las pruebas de aislamiento actuales verifican el control de aplicación,
con un runtime de privilegios reducidos.

Prueba focalizada con PostgreSQL 16 local y un volumen descartable:

    bash tests/postgres/run-restart-qa.sh

Interrumpe un pago sintético antes del commit, reinicia la instancia,
compara los importes efectivos y reintenta dos veces con la misma clave.
El volumen del ensayo se conserva durante el reinicio y se elimina al
terminar. Esta prueba cubre la durabilidad del proceso de PostgreSQL y la
atomicidad SQL. El RPO/RTO y reemplazo del host requieren el entorno
operacional y un destino de respaldo independiente.
