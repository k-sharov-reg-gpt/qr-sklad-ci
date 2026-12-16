#!/usr/bin/env python3
"""Build a deterministic, allow-listed QR-Sklad source bundle from an exact Git commit.

The builder deliberately fails closed until both production dependency lockfiles exist.
It never packages the repository root and never includes user exports or local secrets.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tarfile
from typing import Iterable

ALLOWED_PATHS = (
    "QR_Sklad/qr_sklad_runtime",
    "QR_Sklad/qr_sklad_integrations",
    "QR_Sklad/qr_sklad_model.py",
    "QR_Sklad/db/migrations",
    "QR_Sklad/db/operations/least_privilege_roles.sql",
    "QR_Sklad/deploy",
    "QR_Sklad/scripts/backup_postgres.sh",
    "QR_Sklad/scripts/restore_drill.sh",
    "QR_Sklad/openapi.yaml",
    "QR_Sklad/requirements-runtime.txt",
    "QR_Sklad/requirements-runtime.lock",
    "QR_Sklad/requirements-test.lock",
    "QR_Sklad/web/package.json",
    "QR_Sklad/web/package-lock.json",
    "QR_Sklad/web/index.html",
    "QR_Sklad/web/public",
    "QR_Sklad/web/src",
    "QR_Sklad/web/tsconfig.json",
    "QR_Sklad/web/vite.config.ts",
)
REQUIRED_LOCKS = (
    "QR_Sklad/requirements-runtime.lock",
    "QR_Sklad/requirements-test.lock",
    "QR_Sklad/web/package-lock.json",
)
REQUIRED_FILES = (
    "QR_Sklad/qr_sklad_runtime/api.py",
    "QR_Sklad/qr_sklad_runtime/migrate.py",
    "QR_Sklad/qr_sklad_runtime/worker.py",
    "QR_Sklad/qr_sklad_model.py",
    "QR_Sklad/qr_sklad_integrations/moysklad.py",
    "QR_Sklad/openapi.yaml",
    "QR_Sklad/db/operations/least_privilege_roles.sql",
    "QR_Sklad/web/package.json",
    "QR_Sklad/web/src/main.tsx",
    "QR_Sklad/web/src/App.tsx",
    "QR_Sklad/deploy/qr-sklad-api.service",
    "QR_Sklad/deploy/qr-sklad-worker.service",
)
REQUIRED_MIGRATIONS = tuple(
    f"QR_Sklad/db/migrations/{number:04d}_" for number in range(1, 36)
)
DENIED_SUFFIXES = {
    ".csv", ".xlsx", ".xls", ".ods", ".zip", ".rar", ".7z",
    ".png", ".jpg", ".jpeg", ".webp", ".pem", ".key", ".p12", ".pfx", ".env",
}


class ReleaseBuildError(RuntimeError):
    pass


def git(root: Path, *args: str, binary: bool = False) -> str | bytes:
    result = subprocess.run(
        ["git", *args], cwd=root, check=False,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise ReleaseBuildError(f"git {' '.join(args)} failed: {message}")
    return result.stdout if binary else result.stdout.decode("utf-8").strip()


def is_allowed(path: str) -> bool:
    return any(path == item or path.startswith(item.rstrip("/") + "/") for item in ALLOWED_PATHS)


def is_denied(path: str) -> bool:
    lower = path.lower()
    name = Path(lower).name
    if Path(lower).suffix in DENIED_SUFFIXES:
        return True
    if name == ".env" or (".env." in name and not name.endswith(".env.example")):
        return True
    if name in {"id_rsa", "id_ed25519", "known_hosts", "credentials", "secrets.json"}:
        return True
    return False


def parse_tree(raw: bytes) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for record in raw.split(b"\0"):
        if not record:
            continue
        try:
            meta, path_bytes = record.split(b"\t", 1)
            mode, kind, blob_sha = meta.decode("ascii").split(" ", 2)
            path = path_bytes.decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ReleaseBuildError("cannot parse git tree entry") from exc
        entries.append({"mode": mode, "type": kind, "sha": blob_sha, "path": path})
    return entries


def validate_locks(root: Path) -> None:
    python_locks = [root / REQUIRED_LOCKS[0], root / REQUIRED_LOCKS[1]]
    npm_lock = root / REQUIRED_LOCKS[2]
    missing = [str(p.relative_to(root)) for p in (*python_locks, npm_lock) if not p.is_file()]
    if missing:
        raise ReleaseBuildError("missing required dependency lockfile(s): " + ", ".join(missing))
    for lock_path in python_locks:
        lock_text = lock_path.read_text(encoding="utf-8")
        if "--hash=sha256:" not in lock_text:
            raise ReleaseBuildError(
                f"{lock_path.relative_to(root)} must be resolver-generated with SHA-256 hashes"
            )
        pinned = [
            line for line in lock_text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
            and "==" in line and not line.lstrip().startswith("--hash=")
        ]
        if not pinned:
            raise ReleaseBuildError(f"{lock_path.relative_to(root)} contains no pinned packages")
    try:
        npm_data = json.loads(npm_lock.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseBuildError("package-lock.json is not valid JSON") from exc
    if not isinstance(npm_data, dict) or int(npm_data.get("lockfileVersion", 0)) < 3:
        raise ReleaseBuildError("package-lock.json must use lockfileVersion 3 or newer")
    if not isinstance(npm_data.get("packages"), dict) or "" not in npm_data["packages"]:
        raise ReleaseBuildError("package-lock.json is missing the root package record")


def build(args: argparse.Namespace) -> dict[str, str]:
    root = Path(args.repo_root).resolve()
    top = Path(str(git(root, "rev-parse", "--show-toplevel"))).resolve()
    if root != top:
        raise ReleaseBuildError(f"repo-root must be the Git root: {top}")

    expected = args.expected_sha.lower()
    if not re.fullmatch(r"[0-9a-f]{40}", expected):
        raise ReleaseBuildError("--expected-sha must be a full 40-character commit SHA")
    actual = str(git(root, "rev-parse", "HEAD"))
    if actual != expected:
        raise ReleaseBuildError(f"HEAD mismatch: expected {expected}, found {actual}")
    git(root, "cat-file", "-e", f"{expected}^{{commit}}")

    status = str(git(root, "status", "--porcelain=v1", "--untracked-files=all"))
    if status:
        raise ReleaseBuildError("working tree is not clean; refusing to package")

    output = Path(args.output_dir).resolve()
    if output == root or root in output.parents:
        raise ReleaseBuildError("output directory must be outside the repository")

    validate_locks(root)

    tree_raw = git(root, "ls-tree", "-r", "-z", "--full-tree", expected, binary=True)
    entries = parse_tree(tree_raw if isinstance(tree_raw, bytes) else tree_raw.encode())
    selected = [entry for entry in entries if is_allowed(entry["path"])]
    if not selected:
        raise ReleaseBuildError("allow-list selected no files")

    selected_paths = {entry["path"] for entry in selected}
    for required in REQUIRED_FILES:
        if required not in selected_paths:
            raise ReleaseBuildError(f"required runtime file is missing: {required}")
    for prefix in REQUIRED_MIGRATIONS:
        if not any(path.startswith(prefix) and path.endswith(".sql") for path in selected_paths):
            raise ReleaseBuildError(f"required migration is missing: {prefix}*.sql")
    for required in REQUIRED_LOCKS:
        if required not in selected_paths:
            raise ReleaseBuildError(f"required lockfile is not in package allow-list: {required}")

    bad = [entry["path"] for entry in selected if is_denied(entry["path"]) or entry["mode"] not in {"100644", "100755"} or entry["type"] != "blob"]
    if bad:
        raise ReleaseBuildError("unsafe or unsupported file(s) in release allow-list: " + ", ".join(bad))

    inventory = []
    for entry in sorted(selected, key=lambda item: item["path"]):
        content = git(root, "cat-file", "blob", entry["sha"], binary=True)
        assert isinstance(content, bytes)
        inventory.append({
            "path": entry["path"],
            "git_blob_sha": entry["sha"],
            "sha256": hashlib.sha256(content).hexdigest(),
            "mode": entry["mode"],
            "size": len(content),
        })

    archive_args = ["archive", "--format=tar", "--prefix=qr-sklad/", expected, "--", *ALLOWED_PATHS]
    tar_data = git(root, *archive_args, binary=True)
    assert isinstance(tar_data, bytes)
    with tarfile.open(fileobj=io.BytesIO(tar_data), mode="r:") as archive:
        archived_files = {
            member.name.removeprefix("qr-sklad/")
            for member in archive.getmembers()
            if member.isfile()
        }
    if archived_files != selected_paths:
        missing = sorted(selected_paths - archived_files)
        unexpected = sorted(archived_files - selected_paths)
        raise ReleaseBuildError(
            f"archive inventory mismatch; missing={missing}, unexpected={unexpected}"
        )
    output.mkdir(parents=True, exist_ok=True)
    archive_path = output / f"qr-sklad-{expected}.tar.gz"
    fd, temp_name = tempfile.mkstemp(prefix=".qr-sklad-release-", dir=output)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with temp_path.open("wb") as raw_file:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_file, mtime=0, compresslevel=9) as gz:
                gz.write(tar_data)
        archive_sha = hashlib.sha256(temp_path.read_bytes()).hexdigest()
        temp_path.replace(archive_path)
    finally:
        temp_path.unlink(missing_ok=True)

    remote = str(git(root, "config", "--get", "remote.origin.url"))
    match = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", remote)
    if not match:
        archive_path.unlink(missing_ok=True)
        raise ReleaseBuildError("origin must identify a GitHub owner/repository; credentials are never copied into the manifest")
    manifest = {
        "schema_version": 1,
        "release_tier": "staging_candidate",
        "repository": match.group(1),
        "commit_sha": expected,
        "archive": archive_path.name,
        "archive_sha256": archive_sha,
        "archive_size": archive_path.stat().st_size,
        "dependency_locks": list(REQUIRED_LOCKS),
        "file_count": len(inventory),
        "files": inventory,
        "built_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "production_approval": False,
        "note": "Staging candidate only; production release requires separate evidence and approval.",
    }
    manifest_path = output / f"qr-sklad-{expected}.manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    checksum_path = output / f"qr-sklad-{expected}.tar.gz.sha256"
    checksum_path.write_text(f"{archive_sha}  {archive_path.name}\n", encoding="ascii")
    return {"archive": str(archive_path), "manifest": str(manifest_path), "sha256": archive_sha}


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)
    try:
        result = build(args)
    except ReleaseBuildError as exc:
        print(f"RELEASE BLOCKED: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
