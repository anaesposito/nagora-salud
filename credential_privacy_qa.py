"""Offline QA only: minimize expired credentials in a NEW synthetic demo copy.

Never mutates the source, never operates against a real-account database, and
does not establish a data retention policy or claim forensic secure deletion.
"""
import argparse
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path


CREDENTIAL_TABLES = ('session', 'recovery', 'email_recovery')


def _require_demo_only(db):
    # Reject any mixed or real-account database; fail closed on unexpected schema.
    row = db.execute("SELECT COUNT(*) FROM account WHERE demo IS NULL OR demo<>1").fetchone()
    if row[0]:
        raise ValueError('La fuente contiene cuentas no demo. Operación rechazada.')


def minimize_copy(source, output, *, confirm_synthetic=False, now=None):
    """Create a never-overwritten, minimized local copy; return aggregate counts only."""
    if confirm_synthetic is not True:
        raise ValueError('Confirmá expresamente que la fuente contiene datos ficticios.')
    source, output = Path(source), Path(output)
    if not source.is_file() or not output.parent.is_dir():
        raise ValueError('Se requiere una base SQLite local y un directorio de destino existente.')
    artifacts = [output,*[Path(str(output)+suffix) for suffix in ('-wal','-shm','-journal')]]
    if any(path.exists() or path.is_symlink() for path in artifacts) or source.resolve()==output.resolve():
        raise ValueError('El destino debe ser un archivo nuevo, distinto de la fuente.')
    now = int(time.time()) if now is None else now
    if type(now) is not int or now < 0:
        raise ValueError('El instante de verificación no es válido.')
    # Read-only transaction fixes the snapshot before the backup; new commits
    # cannot introduce a non-demo account between the check and the copy.
    with tempfile.TemporaryDirectory(prefix='.nagora-privacy-', dir=output.parent) as folder:
        staged = Path(folder)/'copy.sqlite'
        fd = os.open(staged, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600)
        os.close(fd)
        counts = {}
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro', uri=True)) as original:
            original.execute('PRAGMA query_only=ON')
            original.execute('BEGIN')
            _require_demo_only(original)
            with closing(sqlite3.connect(staged)) as copy:
                original.backup(copy)
                _require_demo_only(copy)
                copy.execute('PRAGMA journal_mode=DELETE')
                copy.execute('PRAGMA foreign_keys=ON')
                copy.execute('PRAGMA secure_delete=ON')
                with copy:
                    copy.execute('BEGIN IMMEDIATE')
                    for table in CREDENTIAL_TABLES:
                        # Table names are closed constants; timestamps use bound values.
                        cursor = copy.execute(f'DELETE FROM {table} WHERE expires<=?', (now,))
                        counts[table] = cursor.rowcount
                if copy.execute('PRAGMA integrity_check').fetchone()!=('ok',):
                    raise ValueError('La copia no superó la verificación de integridad.')
                if copy.execute('PRAGMA foreign_key_check').fetchone() is not None:
                    raise ValueError('La copia no superó la verificación de referencias.')
        # Staging is in the destination directory. An atomic hard link prevents
        # overwriting any destination created during processing. No sidecars
        # from the staging DB are exposed.
        os.link(staged, output)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description='QA local de credenciales vencidas: crea una copia sintética; no modifica la fuente.')
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--confirm-synthetic',action='store_true', help='Confirmación obligatoria de datos ficticios')
    args=parser.parse_args(argv)
    try:
        counts=minimize_copy(args.source,args.output,confirm_synthetic=args.confirm_synthetic)
    except (ValueError, OSError, sqlite3.Error):
        # Do not disclose paths, account data, tokens, digests, or exception internals.
        parser.exit(1,'No se generó una copia. Verificá una fuente local solo demo, un destino nuevo y la confirmación de datos ficticios.\n')
    print(json.dumps({'removed_expired_credentials':counts},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
