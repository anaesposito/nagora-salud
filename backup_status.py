"""Read-only health probe for completed Nagora SQLite backups. No delivery or network."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import time

from backup_worker import INTERVAL, NAME

REQUIRED_TABLES = {'account', 'movement', 'settlement', 'audit', 'payment_revision', 'liquidation'}


def check_backup(directory, *, now=None, max_age=INTERVAL):
    """Return (status, age_seconds) for the newest completed worker-owned snapshot.

    The caller provides a protected backup directory, not the application DB.
    Never writes to a copy or falls back to an older backup on integrity failure.
    """
    now = time.time() if now is None else now
    if max_age <= 0:
        raise ValueError('El límite debe ser positivo.')
    directory = Path(directory)
    try:
        if directory.is_symlink() or not directory.is_dir():
            return 'unavailable', None
        candidates = []
        for path in directory.iterdir():
            if not NAME.fullmatch(path.name) or path.is_symlink() or not path.is_file():
                continue
            try:
                stamp = datetime.strptime(path.name[7:23], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                return 'invalid_name', None
            candidates.append((stamp, path.stat().st_mtime_ns, path.name, path))
        if not candidates:
            return 'missing', None
        stamp, _, _, newest = max(candidates)
        age = int(now-stamp)
        if stamp > now:
            return 'clock_error', None
        if now-stamp > max_age:
            return 'stale', age
        # Completed backups are standalone immutable read-only files. No SQLite
        # journal, temporary copy, account details or raw errors are emitted.
        with closing(sqlite3.connect(newest.absolute().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                return 'corrupt', age
            if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
                return 'invalid_relations', age
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED_TABLES.issubset(names):
                return 'invalid_schema', age
        return 'healthy', age
    except sqlite3.Error:
        return 'corrupt', None
    except OSError:
        return 'unavailable', None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--max-age-seconds', type=int, default=INTERVAL)
    args = parser.parse_args()
    if args.max_age_seconds <= 0:
        parser.error('El límite debe ser positivo.')
    status, age = check_backup(args.directory, max_age=args.max_age_seconds)
    suffix = f' age_seconds={age}' if age is not None else ''
    print(f'backup_status {status}{suffix}', flush=True)
    return 0 if status == 'healthy' else 1


if __name__ == '__main__':
    raise SystemExit(main())
