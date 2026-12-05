"""Read-only scans for the E-105 release copies and both sides of recovered changes."""
import hashlib
import json
import os
import re
import stat
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MEDIA = "docs/acceptance/visitor-media/runtime-media.json"
BACKUP_PATH = re.compile(
    r"(?:^|/)(?:\.git|\.ssh|\.gnupg|\.aws|backups?|protected(?:[-_]backups?)?|"
    r"(?:recovery|database|postgres)[-_]backups?)(?:/|$)|"
    r"(?:^|/)(?:\.env(?:\..+)?|id_(?:rsa|ed25519)|credentials(?:\.json)?|pgpass)$|"
    r"\.(?:bak|backup|bundle|dump|sqlite3?|db|sql|tgz|gz|bz2|xz|zst|zip|7z|tar|rar|key|pem|p12|pfx)$", re.I
)
# Source files require a quoted literal. Env and shell assignments may contain a bare value.
KEY = rb"(?:[A-Za-z0-9_]*(?:PASSWORD|PASSWD|API_KEY|ACCESS_KEY|SECRET|TOKEN)|SMTP_PASS|ADMIN_TOTP_KEY|TURNSTILE_SECRET_KEY)"
LITERAL = rb"[A-Za-z0-9+/_.=@!%-]{8,}"
CREDENTIAL = re.compile(rb"""(?i)(?<![A-Za-z0-9_])""" + KEY + rb"""["']?[ \t]*[:=][ \t]*["']""" +
                        LITERAL + rb"""["']""")
BARE = re.compile(rb"(?im)^[ \t]*(?:export[ \t]+)?" + KEY + rb"[ \t]*[:=][ \t]*" + LITERAL + rb"(?:[ \t#\r\n]|$)")
ENV_FILES = {".env", ".sh", ".envrc", ".ini", ".conf", ".yaml", ".yml", ".toml", ".properties", ".template"}
TOKEN = re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{32,}|github_pat_[A-Za-z0-9_]{40,}|"
                   rb"(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|"
                   rb"sk-(?:proj-)?[A-Za-z0-9_-]{24,}|-----BEGIN (?:[A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?)-----)")
DB_PASSWORD = re.compile(rb"(?i)(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?)://[^/@\s:$]*:[^@\s/$]+@")
MAGIC = (b"PGDMP", b"SQLite format 3\0", b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b",
         b"7z\xbc\xaf\x27\x1c", b"Rar!", b"\x28\xb5\x2f\xfd", b"BZh", b"\xfd7zXZ\0",
         b"# v2 git bundle", b"# v3 git bundle")
PATCH_PATH = re.compile(rb'(?m)^(?:---|\+\+\+) [ab]/([^\r\n\t]+)')


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, check=True).stdout


def protected(path):
    parent, _, name = path.rpartition("/")
    return bool(BACKUP_PATH.search(parent if name in {".env.example", ".env.template"} else path))


def inspect_blob(path, data):
    rules = set()
    if protected(path):
        rules.add("protected-filename")
    if (data.startswith(MAGIC) or data[257:262] == b"ustar" or
            b"-- PostgreSQL database dump" in data or b"-- MySQL dump" in data):
        rules.add("backup-or-archive-content")
    if data.startswith(b"version https://git-lfs.github.com/spec/v1"):
        rules.add("uninspected-lfs-object")
    if TOKEN.search(data):
        rules.add("credential-signature")
    # Avoid a full case-insensitive regex walk through media for each text-only prefix.
    lower = data.lower()
    if b"://" in data and DB_PASSWORD.search(data):
        rules.add("credential-uri")
    if any(word in lower for word in (b"password", b"passwd", b"secret", b"token", b"_key", b"smtp_pass")):
        name = path.rsplit("/", 1)[-1].lower()
        env_like = name.startswith(".env") or Path(name).suffix in ENV_FILES
        if CREDENTIAL.search(data) or (env_like and BARE.search(data)):
            rules.add("credential-assignment")
    if path.lower().endswith((".patch", ".diff")):
        if any(protected(name.decode("utf-8", "replace")) for name in PATCH_PATH.findall(data)):
            rules.add("protected-path-in-patch")
    return sorted(rules)


def record(findings, path, rules):
    if rules:
        # Even a filename can contain a credential. The id can be reproduced from Git's relative path.
        area = path.partition("/")[0]
        findings.append({"area": area + "/" if area in {"public", "docs", "src", "deploy", "tests", "e2e"} else "repository",
                         "pathId": hashlib.sha256(path.encode()).hexdigest(), "rules": sorted(rules)})


@lru_cache(maxsize=1024)
def git_rules(path, mode, oid):
    if mode not in ("100644", "100755"):
        return ["uninspected-special-entry"]
    return inspect_blob(path, git("cat-file", "blob", oid))


def scan_diff(start, end):
    raw = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--raw", "--no-abbrev",
              "-z", start, end, "--").split(b"\0")[:-1]
    paths, hits = [], []
    versions = 0
    for header, filename in zip(raw[::2], raw[1::2]):
        old_mode, new_mode, old_id, new_id, _ = header[1:].decode("ascii").split()
        path = filename.decode("utf-8")
        paths.append(path)
        rules = set()
        for mode, oid in {(old_mode, old_id), (new_mode, new_id)}:
            if mode != "000000":
                versions += 1
                rules.update(git_rules(path, mode, oid))
        record(hits, path, rules)
    return {"from": start, "to": end, "pathCount": len(paths), "versionsScanned": versions,
            "findings": hits}, paths


def is_link(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def raise_walk_error(error):
    raise error


def scan_release(revision):
    tracked = set(git("ls-tree", "-rz", "--name-only", revision, "--", "public").decode().split("\0")) - {""}
    media = json.loads(git("show", revision + ":" + MEDIA))["files"]
    media_paths = {item["path"] for item in media}
    digests = {}
    issues, hits, seen = [], [], set()
    public = ROOT / "public"
    if not tracked or not media:
        issues.append("empty-release-inventory")
    if len(media_paths) != len(media):
        issues.append("duplicate-release-manifest-path")
    if is_link(public):
        raise ValueError("public-root-is-link")
    for root, dirs, files in os.walk(public, onerror=raise_walk_error):
        for name in sorted(dirs + files):
            entry = Path(root, name)
            path = entry.relative_to(ROOT).as_posix()
            if is_link(entry) or (name in files and not entry.is_file()):
                if name in dirs:
                    dirs.remove(name)
                record(hits, path, ["uninspected-special-entry"])
                continue
            if name in dirs:
                continue
            seen.add(path)
            data = entry.read_bytes()
            record(hits, path, inspect_blob(path, data))
            if path in media_paths:
                digests[path] = hashlib.sha256(data).hexdigest()
    matched = sum(item["path"] in digests and digests[item["path"]] == item["sha256"] for item in media)
    if seen != tracked or git("diff", "--no-ext-diff", "--name-only", "-z", revision, "--", "public"):
        issues.append("worktree-release-differs-from-revision")
    if matched != len(media):
        issues.append("release-manifest-mismatch")
    if hits:
        issues.append("release-scan-findings")
    return {"scope": "public/", "trackedPaths": len(tracked), "filesScanned": len(seen),
            "extraPaths": len(seen - tracked), "missingPaths": len(tracked - seen), "mediaManifest": MEDIA,
            "manifestEntries": len(media), "matchingDigests": matched, "findings": hits, "unmet": issues}
