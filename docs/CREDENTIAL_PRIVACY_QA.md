# #39 — minimización QA de credenciales vencidas (solo sintético)
Aun cuando la aplicación rechaza una sesión o un código vencido, el digest puede permanecer hasta una operación posterior. Esta prueba técnica demuestra que se puede minimizar ese residuo sin tocar movimientos, saldos, auditoría, contactos ni cuentas. No se define una política de retención de datos reales.

## Límite estricto
- **Sólo copia desechable local**, con fuente explícitamente ficticia y todas las cuentas marcadas demo. Una sola cuenta no demo rechaza toda la operación.
- La fuente debe estar cerrada/offline. Se abre en modo lectura, se comprueba el tipo de cuentas sobre la misma instantánea que se copia, y nunca se ejecutan borrados sobre ella.
- El destino debe ser nuevo, separado de la fuente, sin archivos SQLite auxiliares previos. La copia se genera primero en un directorio temporal privado; se publica sin sobreescribir otro archivo.
- Únicas filas eliminadas de la nueva copia: `session`, `recovery` y `email_recovery` cuya expiración es menor o igual al instante actual, usando el mismo criterio de vencimiento de la app. Se reproducen verificación de integridad y claves foráneas. Credenciales activas y toda otra tabla se conservan.
- `auth_attempt`, cuentas demo, contactos, ledger financiero, auditoría e idempotencia quedan fuera del alcance. No hay tarea automática, servicio externo, cambio de rutas, ni operación de producción.
- La salida de terminal contiene únicamente recuentos por tabla. No registra identificadores, correos, códigos, tokens ni digests. SQLite `secure_delete` reduce residuos en las filas eliminadas de la copia, pero no certifica borrado forense ni elimina respaldos existentes. No usar esta herramienta como flujo de supresión de datos reales.

## Ejecución de laboratorio
Con una base ficticia creada y cerrada localmente y un destino nuevo:
```
python credential_privacy_qa.py ./demo-ficticia.sqlite ./copia-temporal.sqlite --confirm-synthetic
python -m unittest test_credential_privacy_qa -v
```
En la prueba, expiración anterior/igual/posterior al cutoff: 2 eliminaciones por tabla de credenciales y una activa preservada; repetición sobre otra copia arroja cero eliminaciones. Se comparan todas las demás tablas, contenido de origen y rechazo de bases con modo real (sólo fixture, sin datos personales reales).

El paso pendiente #39 exige asesoría jurídica y decisión de producto sobre finalidad, legitimación, derechos, tratamiento de identificadores, retención/borrado de registros y copias, terceros y transferencias. No declara cumplimiento. #37 bloquea habilitación de cuentas reales.
