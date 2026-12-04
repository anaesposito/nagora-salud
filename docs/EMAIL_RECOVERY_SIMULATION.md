# Recuperación por correo — primera etapa #13 / #36

**Estado:** módulo, rutas HTTP y UI para recuperar contraseña implementados; pruebas backend aprobadas con cuentas ficticias y transporte en memoria, navegador pendiente. La inyección del transporte es explícita desde el test; la ejecución normal no tiene transporte y no se habilita por variable de entorno. Sin proveedor ni envío real. No autoriza usuarios reales; #37 continúa bloqueado para lanzamiento.

## Contrato de las rutas simuladas

- La pantalla pide primero un correo (una acción principal: solicitar código), luego código y nueva contraseña. No revelar si el correo pertenece a una cuenta.
- El servidor rechaza solicitud y redención en modo demo, aplicar los límites persistentes existentes de dirección/identificador a cada ruta antes de acceder al servicio y usar las transacciones de escritura BEGIN IMMEDIATE. Sin sesión sólo se permite solicitar código cuando se inyecta el transporte de pruebas; el servidor habitual lo rechaza. En ambos modos reales #37 sigue bloqueado.
- request_code(db, email, transport) produce un texto neutral para correos sintácticamente válidos existentes, desconocidos, demo, en enfriamiento o con fallo controlado de entrega. No devuelve códigos. El transport inyectado recibe código sólo para una cuenta no demo; por ahora se usa exclusivamente MemoryTransport en tests.
- Código aleatorio de alta entropía y digest SHA-256; vence a los 15 minutos. Sólo un código de correo activo por cuenta; reemisión tras 60 segundos. La recuperación por correo no invalida el código offline que la persona eligió generar previamente.
- redeem_code(db, email, code, password, encode_password) verifica vencimiento, consume código y revoca sesiones y códigos offline. El cambio por código offline revoca también email_recovery para evitar supervivencia de credenciales.
- La API simulada reutiliza límites persistentes, Origin y reglas de sesión actuales. Pendientes para envío real: monitoreo sin correo ni código en logs, caducidad operativa y respuesta indistinguible por tiempos, no sólo por texto.

El contrato de transporte actual es un doble para pruebas, no un proveedor listo para producción: no se debe realizar un envío de red dentro de la transacción de SQLite ni confiar en que entrega aceptada equivale a commit confirmado. Diseñar desacople seguro de persistencia y entrega, y comportamiento de reintento antes de conectar un servicio. No persistir código claro en una cola sin revisión de seguridad. La entrega real queda bloqueada por remitente verificado, autorización, revisión de proveedor y controles #37.

## Pruebas reproducibles

python -m unittest -v test_email_recovery usa SQLite temporal y un transporte sin red. Cubre alta/login reales en HTTP contra servidor local y recuperación simulada a nivel servicio, consumo, sesión previa invalidada, nuevo login, aislamiento, rechazo de código inválido/vencido, reemisión/fallo, respuesta neutral, concurrencia y eliminación de credenciales en restauración. python -m unittest -v test_email_recovery_http prueba las rutas HTTP de extremo a extremo, código inválido/vencido, rate limit, Origin, revocación cruzada de credenciales y bloqueo de demo o transporte ausente. python tests/email_recovery_browser.py automatiza recorrido y capturas de móvil y escritorio con la misma inyección, sin exponer códigos en capturas. El binario Chromium local no está disponible; resultado de navegador pendiente de CI.
