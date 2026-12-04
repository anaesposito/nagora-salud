# #39 — ejercicio técnico de derechos, exclusivamente sintético
**Estado: laboratorio de copia, no flujo autorizado para personas reales.** No agrega campos a ficha ni al ledger, ninguna ruta HTTP, base de datos operativa, correo ni modificación de producción. La política de supresión/anonimización no está aprobada. El resultado demuestra minimización de identificadores directos, no anonimización certificada.

## Flujo que se ensaya
| Etapa | Control técnico en el laboratorio |
|---|---|
| Solicitud | ID opaco, cuenta autorizada, ficha y operación (acceso, rectificación o minimización). Estado pendiente. |
| Aprobación | Requiere misma cuenta y marca explícita de verificación de identidad simulada. No es un mecanismo real de identidad. |
| Ejecución | Solo la solicitud aprobada y su cuenta; nueva transacción; no reejecutar una solicitud terminada. |
| Acceso | Paquete temporal de ficha y movimientos enlazados: fecha, importe, caja/saldo, estado e historial de pago reducido a ID/importe/fecha/versión. Excluye otras fichas, movimientos no vinculados, textos libres, credenciales, pagador y totales globales. El alcance de una respuesta legal real requiere evaluación adicional. |
| Rectificación | Cambia sólo nombre/contacto en la copia; validación exacta de campos existentes, preserva archivo y relaciones. Rechaza ficha ya minimizada sin revisión. |
| Minimización | En copia: contacto a NULL, nombre genérico (restricción de ficha), archivo activo. ID y enlaces al ledger se conservan, así como toda otra tabla y auditoría. Queda **revisión requerida**, nunca «anonimizado» ni «suprimido». |
| Trazabilidad | Solicitud, cuenta, ID de ficha, operación y estado en memoria, sin nombre/contacto, datos anteriores, reemplazo ni paquete. No se define plazo ni almacenamiento de solicitudes reales. |

La comprobación de residuos cuenta campos de texto vinculados a la cuenta que contengan los identificadores directos presentes en la ficha al minimizar. No imprime textos. Un cero no prueba ausencia de identificadores: variantes, antiguos valores, alias, codificaciones, datos fuera de SQLite, copias, archivos y exportaciones quedan fuera. No se altera historial ni auditoría inmutable para ocultar coincidencias. Un ID estable con movimientos vinculados permite potencial reidentificación: esta prueba de minimización no acredita anonimización legal, supresión o eliminación forense. La copia usa secure_delete sin prometer borrado irreversible; la fuente se conserva intencionalmente.

## Cómo verificar
```
python -m unittest test_privacy_rights_qa -v
python privacy_rights_qa.py
python privacy_rights_qa.py --simulate-residual
```
Ambas ejecuciones generan internamente dos cuentas ficticias demo, SQLite temporal y copia nueva. No se acepta ruta/archivo/DSN de entrada. Se ensaya corrección de un centavo dentro del historial y acceso a una sola ficha vinculada. La salida contiene sólo recuentos y banderas; la segunda prueba siembra una referencia ficticia en concepto financiero y demuestra que la detecta en concepto y auditoría sin borrarlas. La copia y la fuente se eliminan al concluir el proceso.

## Decisiones imprescindibles antes de implementar rutas reales
- Determinar responsable/encargado y autoridad que puede verificar identidad y autorizar cada solicitud. No inferir identidad por coincidencia de nombre/correo ni guardar documentos de identidad sin decisión aprobada.
- Revisar alcance de datos, exclusiones de terceros, verificación segura y entrega al titular, comunicación de rectificación y criterio de negativa/escalación; revisar plazos y políticas con asesoría competente, no codificarlos aquí.
- Definir si y cómo conservar identificador estable, vínculo financiero, histórico de solicitudes y datos de auditoría; evaluar copias, CSV, texto libre y proveedores. No aplicar supresión real sin política explícita.
- Validar aislamiento, idempotencia y concurrencia del futuro flujo autenticado; auditar seguridad y privacidad antes de habilitar. #37 sigue bloqueando usuarios reales.
