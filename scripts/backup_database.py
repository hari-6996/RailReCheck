"""Create a consistent SQLite backup, including notes and uploaded field photos."""

import argparse
import os
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def backup(source, target):
    if target.exists():
        raise FileExistsError("Choose a new backup filename.")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        src = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        dest = sqlite3.connect(name)
        try:
            src.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Backup failed integrity check.")
        finally:
            dest.close()
            src.close()
        # A hard link publishes the verified copy atomically and only if the target is new.
        os.link(name, target)
    finally:
        name.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        backup(ROOT / "data/railrecheck.sqlite", args.output)
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(str(exc))
    print("Saved:", args.output.resolve())
