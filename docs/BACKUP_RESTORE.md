# Respaldo y recuperación

Herramienta local: `python backup.py backup origen.sqlite copia-nueva.sqlite`.
Usa la API de SQLite (incluye transacciones confirmadas en WAL), verifica integridad
y claves foráneas y rechaza destinos existentes. No copiar únicamente el archivo
principal mientras la aplicación está activa. La copia contiene datos privados:
guardarla fuera del repositorio y del directorio público, con permisos restringidos
y cifrado del disco/almacenamiento. En Windows verificar ACL del directorio;
los permisos POSIX no sustituyen ese control.

## Restauración ensayada

1. Detener el servicio de destino. Conservar la base anterior para rollback.
2. Ejecutar `python backup.py restore copia.sqlite restaurada-nueva.sqlite`.
3. La restauración verifica integridad y relaciones, y elimina sesiones y códigos
   de recuperación para no resucitar credenciales revocadas desde el respaldo.
4. Iniciar el servidor apuntando `NAGORA_DB` al archivo restaurado; comprobar login,
   cuentas, movimientos, pagos, ajustes y totales. Regenerar códigos de recuperación.
5. Medir duración y pérdida de datos respecto del último respaldo verificado.

Prueba automatizada: `test_restore_preserves_finances_and_revokes_credentials`
restaura una base ficticia y comprueba centavos, sesiones y códigos. También se
comprueba rechazo de sobrescritura y eliminación de una copia corrupta fallida.
Esto no constituye un ensayo sobre infraestructura productiva.

## Automatización horaria y retención

Product Owner eligió el 13/11/2026 respaldo cada hora y retención de 30 días.
Ejecutor: `python backup_worker.py origen.sqlite directorio-protegido --loop`.
Sin `--loop` ejecuta una vez y puede usarse con un programador horario externo.
Tras generar una copia verificada elimina solo archivos propios con el patrón
estricto generado por el ejecutor, mayores a 30 días. No recorre subdirectorios,
no sigue enlaces y nunca elimina el origen. Si falla la copia, no rota respaldos
y finaliza con código 1 para alertar al supervisor.

Todavía NO se activó el proceso en un alojamiento ni se configuró almacenamiento
externo. El RPO objetivo es una hora mientras el ejecutor opere correctamente;
no es un RPO medido ni garantizado. Faltan RTO, destino externo cifrado,
responsables, alertas por fallo/ausencia de copia y revisión de ACL. Una copia
en el mismo disco no protege ante pérdida del host. El supervisor debe reiniciar
el ejecutor y avisar ante fallos; no ocultar una cadena de fallos con reinicios.

## Monitor local de respaldo (no activado)

El worker publica un nombre de respaldo definitivo sólo tras terminar la copia y
verificarla. El archivo temporal `.partial` permanece fuera del patrón de rotación
mientras se copia. La publicación usa un enlace duro atómico dentro del mismo
directorio, sin sobrescribir una copia previa. El destino previsto debe permitir
esta operación; si falla, el proceso devuelve 1, conserva respaldos anteriores
y no rota. Un `.partial` remanente tras un cierre abrupto no se considera respaldo
y debe revisarse manualmente; no eliminarlo mientras un worker está activo.

El supervisor podrá ejecutar `python backup_status.py directorio-protegido` desde
el mismo entorno de acceso a copias, cada pocos minutos. Sin configurar ninguna
alerta ni iniciar un scheduler, el monitor ya emite un estado sin ruta, SQL,
nombres ni datos de cuentas:

- `backup_status healthy age_seconds=...`: la copia más reciente cumple antigüedad
  de hasta 3600 segundos, integridad SQLite, claves foráneas y presencia de tablas
  principales. No garantiza que la infraestructura sobreviva un reemplazo de host.
- `missing`, `stale`, `corrupt`, `invalid_relations`, `invalid_schema`,
  `invalid_name`, `clock_error`, `unavailable`: devuelve código de salida 1.
  No ocultar una copia reciente dañada seleccionando una anterior como sana.

El umbral puede ajustarse con `--max-age-seconds N`; el valor por defecto coincide
con RPO objetivo acordado (1 hora, no SLA ni RPO medido). No publicar este monitor
como endpoint HTTP ni usarlo sobre una base en servicio. El supervisor externo
debe alertar también por ausencia de ejecución del propio monitor. Verificar ACL,
cifrado, independencia del destino, comunicación al responsable y RTO en el
entorno autorizado antes de activar. Este cambio no crea servicios ni envía avisos.

## Evaluación de alojamiento sin costo, 04/12/2026

- Render Free: [documentación de discos](https://render.com/docs/disks.md) y
  [límites Free](https://render.com/docs/free.md). El filesystem sin disco es
  efímero ante reinicio/redeploy y Free no incluye discos. Render Free PostgreSQL
  expira 30 días después de creación (14 días de gracia y posterior eliminación).
  La demo actual no constituye almacenamiento durable de cuentas reales.
- [Neon Free](https://neon.com/pricing) ofrece Postgres y 1 GB de almacenamiento
  por proyecto sin límite temporal declarado, sujeto a cuotas. Requiere migración
  de SQLite, reevaluación completa de transacciones, PK/FK, cálculo, aislamiento,
  backups externos, privacidad y revisión contractual. Candidato de evaluación,
  no servicio seleccionado ni recomendado como producción sin esa validación.
- [Supabase Free](https://supabase.com/pricing) ofrece Postgres 500 MB; pausa por
  inactividad y sin backups automáticos/PITR incluidos. También exige migración y
  respaldo independiente.
- [Turso Free](https://turso.tech/pricing) ofrece 5 GB y retención PITR de un día.
  Requeriría revisar adaptador/compatibilidad SQLite, transacciones, backup,
  contrato/DPA y políticas de datos; no satisface por sí solo retención 30 días.

No hay opción comprobada que cumpla por sí sola durabilidad, RPO/retención,
respaldo externo, requisitos legales y autorización con USD 0. No crear cuentas
ni subir datos a estos proveedores hasta tomar una decisión explícita. Una vez
seleccionado el entorno durable, ejecutar ensayo con datos ficticios: reinicio
real de instancia y comprobación de importes e historial, backup/restore a
archivo/servicio independiente, medición RPO/RTO y simulacro de alerta.
