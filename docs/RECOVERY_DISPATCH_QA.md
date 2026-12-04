# #36: despacho de recuperación — diseño y prototipo QA aislado

Complementa al #57 (`4d24d9f`) sin reemplazar la experiencia de recuperación
verificada. Su transporte de memoria se invoca hoy dentro de la transacción
SQLite; un proveedor HTTP real en ese lugar bloquearía escrituras y haría
imposible distinguir aceptación externa de confirmación de la base durante un
fallo. Este prototipo **no es una implementación de producción**.

## Diseño demostrado

1. Solicitud neutral, con el presupuesto de frecuencia/abuso previamente
   aplicado por el servidor. Una transacción registra, para una cuenta conocida
   no demo, una sola orden pendiente.
2. Almacenar únicamente propietario, identificador aleatorio de 256 bits,
   identificador de versión de clave, digest SHA-256, solicitud, expiración,
   próximo intento y lease/contador. No almacenar el destinatario duplicado,
   código, cuerpo de correo, contraseña ni clave. El código es reproducible
   mediante HMAC-SHA256 de identificador aleatorio con separación de dominio,
   clave secreta externa de al menos 32 bytes y versión conocida. Un proceso
   de recuperación real debería obtener esa clave de un gestor de secretos
   autorizado, no del repositorio ni de la base. Comprometer base y clave
   conjuntamente permitiría derivar códigos vivos: rotación, revocación e
   investigación de incidentes obligatorias.
3. El despacho reclama y confirma el lease en una transacción breve. Después
   de cerrar la conexión realiza el envío simulado con identificador estable
   de entrega. Una segunda transacción confirma la aceptación, promueve el
   nuevo digest y borra la orden. El token anterior sigue válido hasta dicha
   promoción (o su propio vencimiento). Sin tráfico de red en la transacción.
4. Fallo: reintentos 30s/60s, máximo tres intentos, lease 45s, plazo general
   máximo 15 min desde la solicitud original. No extender el vencimiento por
   reintentos. Tras agotamiento o vencimiento se purga la orden. Una solicitud
   no crea otra si una está viva. Un timeout sin confirmación puede provocar
   entrega repetida con **el mismo código e identificador**, nunca otro código
   válido. El transporte de memoria demuestra deduplicación por ese ID; no se
   presupone que un futuro proveedor la tenga. Establecer timeout real menor
   que el lease, política de fallo y soporte de idempotencia del proveedor antes
   de autorizarlo. Una entrega aceptada justo antes de un fallo de confirmación
   puede llegar al buzón antes de que se active el código; probar esta ventana y
   el reintento de recuperación en integración antes de producción.
5. Cualquier cambio exitoso de contraseña por correo u offline, invalidación
   administrativa o borrado de titular debe cancelar su orden en **la misma
   transacción** que revoca las credenciales. Una aceptación posterior de un
   envío ya iniciado no puede activar un token cancelado. Un envío en tránsito
   podría llegar igualmente, pero su token es inválido. Restauración: borrar
   todas las órdenes antes de permitir tráfico y despacho, junto a sesiones
   y credenciales restauradas; no reenviar recuperación de un backup.

## Evidencia y límites

`python -m unittest -v test_recovery_dispatch_qa` usa SQLite temporal y
cuentas @example.test. La prueba verifica bloqueo de escritura disponible
durante envío, rollback, digest sin clave/código en volcado, concurrencia,
vencimiento, caída del worker antes de confirmación, reintentos acotados,
clave ausente/equivocada, conservación de token anterior, aislamiento,
cancelación en reset, restauración con hook explícito, código de otro dueño y
transporte exclusivamente simulado. No existe proveedor, endpoint nuevo,
flujo UI adicional, worker programado, migración automática, servicio,
credencial real ni envío de correo externo.

El diseño usa una tabla QA explícita (no en migrations), por lo que no añade
una tabla al esquema PostgreSQL de paridad actual. Integrar más adelante en
un carril pequeño: esquema PostgreSQL/SQLite, bloqueo atómico y reloj UTC,
entrega asíncrona, límites persistentes por cuenta/IP, invalidación en
todas las vías (incluidas recuperación offline y restauración), caducidad
y purga, gestión de keyring, métricas agregadas sin PII, y pruebas HTTP
(reinicios, aislamiento, abuso, respuesta neutral por texto/estado/tiempo).
**No se ha certificado indistinguibilidad temporal**: se eliminó la espera
del proveedor del camino de solicitud por diseño, pero hace falta comparar
latencias conocidas/desconocidas bajo carga y activar controles antiabuso.

Los valores de espera son de prototipo, no SLA. No habilitar ni operar correo
real hasta aprobar #37, verificar identidad de remitente y proveedor, revisar
minimización/retención y respuesta a incidentes, confirmar cuotas/costos
y obtener autorización de la Product Owner. Las pruebas UI del #57 no se
repiten porque este borrador no cambia interfaz ni rutas.

## Port a PostgreSQL 16 QA (#70)

El port reutiliza exactamente el algoritmo de #71 e inyecta la conexión
desechable de #70 (la función de conexión es el único cambio de abstracción;
BIGINT evita límites de epoch/ID al portar la cola). En PostgreSQL, la tabla
se crea exclusivamente bajo `nagora_dispatch_qa` en una base loopback
`nagora_qa` fresca. El laboratorio rechaza cuentas preexistentes o un schema
lab preexistente; las consultas públicas conservan el marker y hash de #70.
No se modifica el schema público, migración, inicializador, rutas ni storage
normal de Nagora.

El runner remoto usa un PostgreSQL 16 efímero y la secuencia
`python -m qa.postgres_recovery_dispatch`. Comprueba relectura tras abrir
nuevas conexiones/reinicializar el storage, exclusión de dos reclamantes
concurrentes, otra escritura de la aplicación en paralelo al envío (lock
timeout acotado), neutralidad, rollback, código estable, reintento, cancelación
y sesión de otra cuenta preservada, digest, caducidad, rechazo de secreto
equivocado y purga simulada. La purga se ejecuta en una transacción **sólo
sobre fixture lab**; no valida pg_dump/pg_restore ni una infraestructura.

Los locks siguen el serializador conservador de #70 y no aseguran escalado
productivo. Este borrador conserva la ruta de recuperación de #57 sin cambios;
falta sustituir su transporte síncrono por un worker real, aplicar la
cancelación/purga en todos los caminos y aprobar #37. Los siguientes pasos
de integración son trasladar la cola a una migración versionada y probar
restore/backup de dicha versión. No incluir el schema lab en copias de
operación ni migrar datos reales.
