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

    def test_totp_and_turnstile_assignments_are_redacted_in_release_and_git_diff(self):
        credential_files = {}
        for index, key in enumerate(("ADMIN_TOTP_KEY", "TURNSTILE_SECRET_KEY"), start=1):
            value = f"synthetic-fixture-value-{index}"
            credential_files[f"public/config-{index}.js"] = f'const {key} = "{value}"\n'
            credential_files[f"public/config-{index}.template"] = f"export {key}={value}\n"
        for path, content in credential_files.items():
            (self.root / path).write_text(content, encoding="utf-8")
        (self.root / "public/.env.example").write_text(
            'NEXT_PUBLIC_TURNSTILE_SITE_KEY=synthetic-public-value\n'
            'TURNSTILE_SITE_KEY="synthetic-public-value"\n'
            'ADMIN_TOTP_KEY=\n'
            'TURNSTILE_SECRET_KEY=""\n'
            'ADMIN_TOTP_KEY=${ADMIN_TOTP_KEY}\n'
            'TURNSTILE_SECRET_KEY="${TURNSTILE_SECRET_KEY}"\n',
            encoding="utf-8",
        )
        self.git("add", "public")
        self.git("commit", "-qm", "credential assignment fixtures")

        expected = sorted(hashlib.sha256(path.encode()).hexdigest() for path in credential_files)
        release = scan.scan_release("HEAD")
        diff, _ = scan.scan_diff("HEAD^", "HEAD")
        for surface, report in (("release", release), ("diff", diff)):
            with self.subTest(surface=surface):
                hits = report["findings"]
                self.assertEqual(sorted(hit["pathId"] for hit in hits), expected)
                for hit in hits:
                    self.assertEqual(hit, {"area": "public/", "pathId": hit["pathId"],
                                           "rules": ["credential-assignment"]})
                serialized = json.dumps(report)
                for key in ("ADMIN_TOTP_KEY", "TURNSTILE_SECRET_KEY", "synthetic-fixture-value"):
                    self.assertNotIn(key, serialized)

    def test_redis_password_only_uri_is_redacted_in_release_and_git_diff(self):
        path = "public/runtime.template"
        (self.root / path).write_bytes(b"SRH_CONNECTION_STRING=redis://:fixture-password@redis:6379\n")
        (self.root / "public/defaults.template").write_bytes(
            b"SRH_CONNECTION_STRING=redis://redis:6379\n"
            b"SRH_CONNECTION_STRING=redis://:@redis:6379\n"
            b"SRH_CONNECTION_STRING=redis://:${REDIS_PASSWORD}@redis:6379\n"
        )
        self.git("add", "public")
        self.git("commit", "-qm", "Redis connection fixtures")
        release = scan.scan_release("HEAD")
        diff, _ = scan.scan_diff("HEAD^", "HEAD")
        expected = {"area": "public/", "pathId": hashlib.sha256(path.encode()).hexdigest(),
                    "rules": ["credential-uri"]}
        for report in (release, diff):
            self.assertEqual(report["findings"], [expected])
            self.assertNotIn("fixture-password", json.dumps(report))
        self.assertIn("release-scan-findings", release["unmet"])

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

    def test_release_manifest_counts_and_checks_every_duplicate_row(self):
        manifest = self.root / scan.MEDIA
        valid = hashlib.sha256(b"image").hexdigest()
        invalid = hashlib.sha256(b"other content").hexdigest()
        for digests, expected_matches in (([invalid, valid], 1), ([valid, invalid], 1), ([valid, valid], 2)):
            with self.subTest(digests=digests):
                rows = [{"path": "public/image", "sha256": digest} for digest in digests]
                manifest.write_text(json.dumps({"files": rows}), encoding="utf-8")
                self.git("add", scan.MEDIA)
                self.git("commit", "-qm", "media inventory")
                report = scan.scan_release("HEAD")
                self.assertEqual(report["manifestEntries"], 2)
                self.assertEqual(report["matchingDigests"], expected_matches)
                self.assertIn("duplicate-release-manifest-path", report["unmet"])
                self.assertEqual("release-manifest-mismatch" in report["unmet"], expected_matches != 2)

    def test_pr_rename_scans_both_endpoints_and_uses_github_policy_paths(self):
        old, new = "src/lib/server/previous.txt", "docs/renamed.txt"
        (self.root / old).parent.mkdir(parents=True)
        (self.root / old).write_bytes(b"first line\nsecond line\nthird line\n")
        workflow = self.root / audit.WORKFLOW
        workflow.parent.mkdir(parents=True)
        workflow.write_bytes(b"test policy\n")
        self.git("add", old, audit.WORKFLOW)
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        policy = self.git("rev-parse", "HEAD:" + audit.WORKFLOW)
        self.git("checkout", "-qb", "candidate")
        self.git("mv", old, new)
        with (self.root / new).open("ab") as file:
            file.write(b"candidate line\n")
        self.git("commit", "-qam", "rename")
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", base)
        self.git("merge", "-q", "--no-ff", "candidate", "-m", "Merge pull request #389 from candidate")
        merge = self.git("rev-parse", "HEAD")
        source = {"url": audit.WEB + "/pull/389", "headRefOid": head, "headRefName": "candidate",
                  "baseRefName": "main"}
        live = dict(source, number=389, state="MERGED", isDraft=False, headRepository={"nameWithOwner": audit.REPO},
                    baseRefOid=base, mergeCommit={"oid": merge}, changedFiles=1, reviewDecision="",
                    statusCheckRollup=[dict(workflowName=wf, name=name, status="COMPLETED", conclusion="SUCCESS")
                                       for wf, name in audit.REQUIRED])
        file_row = {"status": "renamed", "filename": new, "previous_filename": old}

        def github(*args):
            if args[0] == "pr":
                return json.dumps(live).encode()
            if any("/files?" in arg for arg in args):
                return json.dumps(file_row).encode()
            if any("/reviews?" in arg for arg in args):
                return b""
            self.fail("unexpected GitHub request")

        with patch.object(audit, "gh", github), patch.object(audit, "POLICY_BLOB", policy), \
                patch.dict(audit.WITNESSES, {389: new}):
            row = audit.audit_pr(389, source, merge, "app[bot]")
            self.assertEqual(row["prDiff"]["pathCount"], 2)
            self.assertEqual(row["unmet"], [])
            self.assertEqual(row["approval"]["status"], "not_required")
            file_row["previous_filename"] = "different.txt"
            incomplete = audit.audit_pr(389, source, merge, "app[bot]")
            self.assertTrue(incomplete["unmet"])
            self.assertEqual(incomplete["approval"]["status"], "policy-unverified")
