"""Cold backup and rehearsal restore for ATELIER's Docker Compose deployment."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile


FILES = ("postgres.dump", "minio.tar")
WRITERS = ("backend", "worker", "beat", "migrate", "storage", "storage-init")


class RecoveryError(Exception):
    pass


def fingerprint(path):
    with path.open("rb") as stream:
        return {"sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
                "bytes": path.stat().st_size}


def verify(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") != 1
        or not isinstance(manifest.get("project"), str)
        or not isinstance(manifest.get("files"), dict)
        or set(manifest["files"]) != set(FILES)
    ):
        raise RecoveryError("Unexpected manifest format.")
    for name in FILES:
        if fingerprint(directory / name) != manifest["files"][name]:
            raise RecoveryError(f"Backup integrity check failed: {name}")
    with tarfile.open(directory / "minio.tar", "r:") as archive:
        for member in archive:
            if (
                member.name.startswith("/")
                or ".." in member.name.split("/")
                or not (member.isdir() or member.isfile())
            ):
                raise RecoveryError("MinIO archive contains an unsupported entry.")
    return manifest


class Compose:
    def __init__(self, project, files):
        self.base = ["docker", "compose", "-p", project]
        for path in files:
            self.base.extend(["-f", path])

    def run(self, *args, **kwargs):
        return subprocess.run([*self.base, *args], check=True, **kwargs)

    def require_stopped(self):
        for service in WRITERS:
            result = self.run("--profile", "tools", "ps", "-q", "--status", "running",
                              service, stdout=subprocess.PIPE)
            if result.stdout.strip():
                raise RecoveryError(f"Stop {service} before proceeding.")

    def database(self, script, **kwargs):
        return self.run("exec", "-T", "db", "sh", "-ec", script, **kwargs)

    def volume(self, script, **kwargs):
        return self.run("run", "--rm", "--no-deps", "-T", "--entrypoint", "/bin/sh",
                        "storage", "-ec", script, **kwargs)


def backup(compose, project, directory):
    compose.require_stopped()
    if directory.exists():
        raise RecoveryError("Choose a new backup directory.")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".atelier-backup-", dir=directory.parent) as temp:
        staging = Path(temp) / "snapshot"
        staging.mkdir(mode=0o700)
        with (staging / FILES[0]).open("wb") as dump:
            compose.database('pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"', stdout=dump)
        with (staging / FILES[1]).open("wb") as objects:
            compose.volume("test -d /data/.minio.sys && tar -C /data -cf - .", stdout=objects)
        manifest = {
            "format": 1, "project": project,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "files": {name: fingerprint(staging / name) for name in FILES},
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        verify(staging)
        staging.rename(directory)


def restore(compose, project, directory):
    manifest = verify(directory)
    if project == manifest["project"]:
        raise RecoveryError("Restore requires a different, empty Compose project.")
    compose.require_stopped()
    result = compose.database(
        """psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
        SELECT count(*) FROM pg_namespace
        WHERE nspname !~ '^pg_' AND nspname NOT IN ('information_schema', 'public')
        UNION ALL
        SELECT count(*) FROM pg_class JOIN pg_namespace ON pg_namespace.oid = relnamespace
        WHERE nspname = 'public';" """,
        stdout=subprocess.PIPE,
    )
    if result.stdout.split() != [b"0", b"0"]:
        raise RecoveryError("Target PostgreSQL database is not empty.")
    with (directory / FILES[1]).open("rb") as objects:
        compose.volume(
            'test -z "$(find /data -mindepth 1 -print -quit)" '
            '&& tar -C /data -xf -',
            stdin=objects,
        )
    with (directory / FILES[0]).open("rb") as dump:
        compose.database(
            'pg_restore --single-transaction --exit-on-error --no-owner '
            '-U "$POSTGRES_USER" -d "$POSTGRES_DB"',
            stdin=dump,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("-p", "--project")
    parser.add_argument("-f", "--file", action="append")
    args = parser.parse_args()
    if args.action != "verify" and not args.project:
        parser.error("backup and restore require an explicit --project")
    try:
        if args.action == "verify":
            verify(args.directory)
        else:
            compose = Compose(args.project, args.file or ["compose.yaml"])
            action = backup if args.action == "backup" else restore
            action(compose, args.project, args.directory.resolve())
    except (RecoveryError, OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        print(f"Recovery operation failed: {exc}", file=sys.stderr)
        return 1
    print(f"{args.action}: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
