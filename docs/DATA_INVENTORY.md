# Inventario técnico de datos para #39 y #37

| Datos | Flujo y acceso | Tratamiento para revisión |
|---|---|---|
| Cuenta profesional | Nombre y correo en autenticación y perfil. Identificador interno vincula los registros del titular. | Verificar identidad antes de exportar o rectificar. Definir conservación de identificadores al cerrar la cuenta. |
| Contactos administrativos | Nombre/contacto opcionales y vínculo con ingresos de la misma cuenta. Alta, búsqueda, historial y archivo desde la ficha. | El archivo conserva identificadores. La minimización quita identificadores y vínculos administrativos con preservación de movimientos, según ensayo en copia. Tratar la asociación con una actividad sanitaria como potencialmente sensible. |
| Movimientos, cobranzas, gastos y liquidaciones | Importes en centavos, fechas, pagadores, referencias y correcciones. Alimentan indicadores y exportación CSV. | Mantener integridad y trazabilidad. Definir qué identificadores y textos pueden desvincularse y qué evidencia debe conservarse. |
| Auditoría e idempotencia | Acciones, detalles técnicos e identificadores internos. Consistencia de cambios y reintentos. | Revisar valores que se guardan en detalles y payloads. Identificar el mínimo de auditoría y su plazo con asesoría jurídica. |
| Autenticación y recuperación | Hash de contraseña, resúmenes de sesión y códigos, expiración y estado de cola. Los secretos de firma se gestionan por separado en el futuro entorno. | Excluir credenciales de exportaciones de derechos. Aplicar limpieza de vencidos y revocar sesiones, códigos y cola tras restaurar. En la demo no hay despacho real. |
| Copias, descargas y registros técnicos | Copia íntegra para recuperación. CSV descargado por el titular. Registros de HTTP con estados y errores técnicos. | Separar almacenamiento, acceso y retención. Definir cómo reaplicar supresiones vigentes al restaurar, y quién puede acceder y borrar copias y exportaciones controladas. |

Campos libres expuestos a contenido accidental: nombre/contacto de la ficha,
concepto y referencia de movimiento, nombre y condiciones del pagador,
notas de recordatorio, corrección y liquidación. Su límite de longitud no
clasifica el contenido. Usar texto estrictamente administrativo y excluir
diagnósticos, tratamientos y estudios. Revisar avisos de entrada y el
procedimiento de corrección cuando un texto aparece en el historial.

La evidencia actual es sintética. Las herramientas de QA de privacidad
ejercitan acceso, rectificación y minimización en copia, y comparan el
historial financiero antes y después. La exportación CSV ordinaria cubre
movimientos y saldos. Para solicitudes de titulares, falta aprobar el alcance
de la entrega, el proceso de identificación y entrega segura, responsables y
plazos por derecho, retención por categoría, tratamiento de copias e
incidentes, ubicación y contratos de proveedores y eventuales transferencias.
Remitir estos puntos a revisión jurídica argentina en el [Issue #37](https://github.com/anaesposito/nagora-salud/issues/37).
