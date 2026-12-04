# Recuperación por correo — primera etapa #13 / #36

**Estado:** módulo de dominio probado con cuentas ficticias y transporte en memoria. No conectado al servidor, sin proveedor, sin envío real ni cambio de UI. No autoriza usuarios reales; #37 continúa bloqueado para lanzamiento.

## Contrato para conectar las rutas

- La futura pantalla debe pedir primero un correo (una acción principal: solicitar código), luego código y nueva contraseña. No revelar si el correo pertenece a una cuenta.
- El servidor deberá rechazar solicitud y redención en modo demo, aplicar los límites persistentes existentes de dirección/identificador a cada ruta antes de acceder al servicio y usar las transacciones de escritura BEGIN IMMEDIATE. Sin sesión se permitirá solicitar código sólo cuando exista un transporte aprobado.
- request_code(db, email, transport) produce un texto neutral para correos sintácticamente válidos existentes, desconocidos, demo, en enfriamiento o con fallo controlado de entrega. No devuelve códigos. El transport inyectado recibe código sólo para una cuenta no demo; por ahora se usa exclusivamente MemoryTransport en tests.
- Código aleatorio de alta entropía y digest SHA-256; vence a los 15 minutos. Sólo un código de correo activo por cuenta; reemisión tras 60 segundos. La recuperación por correo no invalida el código offline que la persona eligió generar previamente.
- redeem_code(db, email, code, password, encode_password) verifica vencimiento, consume código y revoca sesiones y códigos offline. El futuro cambio por código offline debe revocar también email_recovery para evitar supervivencia de credenciales.
- Se necesitan control anti-abuso para la API y emisión, monitoreo sin correo ni código en logs, caducidad operativa y respuesta indistinguible por tiempos, no sólo por texto. La ruta debe mantener las actuales validaciones y mensajes de contraseña.

El contrato de transporte actual es un doble para pruebas, no un proveedor listo para producción: no se debe realizar un envío de red dentro de la transacción de SQLite ni confiar en que entrega aceptada equivale a commit confirmado. Diseñar desacople seguro de persistencia y entrega, y comportamiento de reintento antes de conectar un servicio. No persistir código claro en una cola sin revisión de seguridad. La entrega real queda bloqueada por remitente verificado, autorización, revisión de proveedor y controles #37.

## Pruebas reproducibles

python -m unittest -v test_email_recovery usa SQLite temporal y un transporte sin red. Cubre alta/login reales en HTTP contra servidor local y recuperación simulada a nivel servicio, consumo, sesión previa invalidada, nuevo login, aislamiento, rechazo de código inválido/vencido, reemisión/fallo, respuesta neutral, concurrencia y eliminación de credenciales en restauración. No prueba las rutas de correo ni interfaz todavía.
