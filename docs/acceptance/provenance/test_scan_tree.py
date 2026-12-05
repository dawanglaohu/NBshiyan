import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import audit
import scan


class ScanTreeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        override = patch.object(scan, "ROOT", self.root)
        override.start()
        self.addCleanup(override.stop)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        (self.root / "public").mkdir()
        (self.root / "public/image").write_bytes(b"image")
        manifest = self.root / scan.MEDIA
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"files": [{"path": "public/image",
                            "sha256": hashlib.sha256(b"image").hexdigest()}]}), encoding="utf-8")
        (self.root / ".gitignore").write_text(".env.private\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "baseline")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root).decode().strip()

    def test_public_includes_ignored_files_and_detects_missing_manifest_copy(self):
        self.assertFalse(scan.scan_release("HEAD")["unmet"])
        (self.root / "public/.env.private").write_bytes(b"")
        (self.root / "public/image").unlink()
        report = scan.scan_release("HEAD")
        self.assertEqual((report["extraPaths"], report["missingPaths"], report["matchingDigests"]), (1, 1, 0))
        self.assertIn("release-manifest-mismatch", report["unmet"])
        self.assertIn("release-scan-findings", report["unmet"])
        self.assertNotIn(".env.private", json.dumps(report))

    def test_recovered_delta_checks_removed_and_added_binary_blobs(self):
        binary = b"\x89PNG\0" + b"ghp_" + b"x" * 36
        old = self.root / "old.png"
        old.write_bytes(binary)
        self.git("add", "old.png")
        self.git("commit", "-qm", "before")
        old.unlink()
        (self.root / "new.jpg").write_bytes(b"PGDMP\0binary")
        self.git("add", "-u")
        self.git("add", "new.jpg")
        self.git("commit", "-qm", "after")
        report, paths = scan.scan_diff("HEAD^", "HEAD")
        self.assertEqual(set(paths), {"old.png", "new.jpg"})
        self.assertEqual(report["versionsScanned"], 2)
        self.assertEqual({rule for hit in report["findings"] for rule in hit["rules"]},
                         {"credential-signature", "backup-or-archive-content"})
        self.assertNotIn("x" * 36, json.dumps(report))

    def test_reuse_witness_counts_only_surviving_candidate_lines(self):
        baseline = self.git("rev-parse", "HEAD")
        path = "public/image"
        (self.root / path).write_bytes(b"line from candidate\nsecond candidate line\n")
        self.git("add", path)
        self.git("commit", "-qm", "candidate")
        head = self.git("rev-parse", "HEAD")
        (self.root / path).write_bytes(b"line from candidate\nreplacement\n")
        self.git("add", path)
        self.git("commit", "-qm", "release")
        with patch.dict(audit.WITNESSES, {389: path}):
            witness = audit.reuse_witness(389, "HEAD", baseline, head, [path])
        self.assertEqual(witness["linesFromCandidate"], 1)
