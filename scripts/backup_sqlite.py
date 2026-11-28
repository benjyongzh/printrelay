"""Consistent online backup of the deployed PrintRelay SQLite database."""
import sqlite3,sys
from pathlib import Path

if len(sys.argv)!=2:
    raise SystemExit('usage: python3 scripts/backup_sqlite.py /protected/backup/path.sqlite3')
source=Path('/opt/stacks/printrelay/data/printrelay.sqlite3')
destination=Path(sys.argv[1])
if not source.is_file() or destination.exists():
    raise SystemExit('source missing or destination already exists')
destination.parent.mkdir(parents=True,exist_ok=True)
with sqlite3.connect(source) as src, sqlite3.connect(destination) as dst:
    src.backup(dst)
destination.chmod(0o600)
print('SQLite backup written:',destination)
