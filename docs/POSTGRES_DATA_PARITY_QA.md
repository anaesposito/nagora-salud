# QA de paridad de migración SQLite → PostgreSQL
Objetivo limitado: demostrar que el esquema PostgreSQL conserva el contenido de todas las tablas de la app en una migración ficticia. **No es una herramienta de migración de producción**: no admite archivos de entrada, host/DSN ni cuentas reales, no realiza cambios a la app, no abre puertos ni usa proveedores externos.

## Fixture
Base SQLite generada exclusivamente dentro de un directorio temporal por las operaciones actuales de dominio, con dos cuentas demo ficticias y auth de prueba. Cubre las 20 tablas de migrations 001–006, 25 FK (incluidas compuestas por propietario), importe máximo en centavos, corrección de un centavo, reversión, dos versiones de liquidación con descuento/retención, vínculos de ficha archivada, convenio, recordatorios y claves repetibles entre cuentas. Se conservan NULL SQL, texto vacío, acentos, comillas, barra invertida, salto de línea y JSON de auditoría sin reinterpretarlos.

## Ejecución
- `python -m unittest test_postgres_parity_fixture -v`: valida el oráculo, límites, FK de origen, historial y detección deliberada de pérdida de un centavo/cambio de tipo/propietario/historial.
- `python -m experiments.postgres_parity.verify`: genera exclusivamente el fixture y reporta recuentos; no contacta ningún servidor.
- El workflow específico de PR usa PostgreSQL 16 en un contenedor efímero etiquetado, red desactivada, sin puertos publicados, DB fija local y vacía. Aplica `migrations_postgres/001_schema.sql` (contrato de #66), importa el fixture en una transacción sin truncar filas y ajusta secuencias de identidades. La herramienta sólo acepta esa clase de contenedor.
- Compara inventario y tipos de todas las columnas (BIGINT para importes), toda fila en multiconjunto exacto tipado, los 25 FK del catálogo incluyendo orden de sus componentes, vista `effective_settlement`, saldo/caja por movimiento y siguiente secuencia de identidades. Reporte exclusivamente de recuentos; se elimina contenedor y volumen al terminar.

## No demuestra
Compatibilidad runtime de Python con PostgreSQL, concurrencia o aislamiento de la app en Postgres, migraciones incrementales, respaldo de producción, eliminación de datos personales ni recuperación ante incidentes. Todo eso requiere validación separada. #37 sigue bloqueando uso real; no autoriza desplegar o contratar.
