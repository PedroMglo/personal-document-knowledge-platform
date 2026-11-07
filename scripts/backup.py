"""Encrypted backup CLI. Restore verifies into a NEW directory, never a live DB."""

import argparse
import json
import os
from pathlib import Path

from knowledge.backup import copy_offsite, restore_new_databases, retain, snapshot, unpack

parser = argparse.ArgumentParser()
sub = parser.add_subparsers(dest="command", required=True)
backup = sub.add_parser("backup")
backup.add_argument("manifest", help="Private JSON: databases {name:DSN_ENV}, files {name:path}")
backup.add_argument("output", type=Path)
backup.add_argument("--key", type=Path, required=True)
backup.add_argument("--quiesced", action="store_true", required=True)
backup.add_argument("--pg-container")
backup.add_argument("--offsite", type=Path)
backup.add_argument("--retain", type=int, default=7)
restore = sub.add_parser("unpack")
restore.add_argument("archive", type=Path)
restore.add_argument("destination", type=Path)
restore.add_argument("--key", type=Path, required=True)
db_restore = sub.add_parser("restore-databases")
db_restore.add_argument("directory", type=Path)
db_restore.add_argument("--admin-dsn-env", required=True)
db_restore.add_argument("--prefix", default="restore_")
db_restore.add_argument("--create-new", action="store_true", required=True)
args = parser.parse_args()
if args.command == "backup":
    config = json.loads(Path(args.manifest).read_text())
    archive = snapshot(
        args.output,
        args.key,
        {k: os.environ[v] for k, v in config["databases"].items()},
        {k: Path(v) for k, v in config["files"].items()},
        quiesced=args.quiesced,
        pg_container=args.pg_container,
    )
    if args.offsite:
        copy_offsite(archive, args.offsite)
    retain(args.output, args.retain)
    print(archive)
elif args.command == "unpack":
    print(unpack(args.archive, args.key, args.destination))
else:
    print(restore_new_databases(args.directory, os.environ[args.admin_dsn_env], args.prefix))
