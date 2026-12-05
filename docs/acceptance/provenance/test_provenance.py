import json
import unittest

from audit import check_approval, check_results, source_issues
from scan import inspect_blob, record


class ProvenanceTests(unittest.TestCase):
    def test_source_requires_exact_head_base_and_branch(self):
        row = {"headRefOid": "a" * 40, "headRefName": "feature", "baseRefName": "main"}
        for field in row:
            with self.subTest(field=field):
                self.assertTrue(source_issues(row, {**row, field: "different"}))
        self.assertTrue(source_issues({}, row))
        self.assertEqual(source_issues(row, row), [])

    def test_required_checks_must_be_present_and_successful(self):
        runs = [dict(workflowName=wf, name=name, status="COMPLETED", conclusion="SUCCESS")
                for wf, name in [("CI", "build-and-audit"), ("CI", "e2e"), ("security-review", "gate")]]
        self.assertFalse(check_results(runs)[1])
        self.assertTrue(check_results(runs[:-1])[1])
        for changes in ({"status": "IN_PROGRESS"}, {"conclusion": "FAILURE"}, {"conclusion": "SKIPPED"}):
            self.assertTrue(check_results(runs[:-1] + [{**runs[-1], **changes}])[1])

    def test_approval_is_bound_to_actor_state_and_head(self):
        review = {"user": {"login": "reviewer[bot]"}, "state": "APPROVED", "commit_id": "a" * 40, "id": 1}
        def evaluate(rows, required=True):
            return check_approval(required, "reviewer[bot]", "a" * 40, rows)
        self.assertEqual(evaluate([]), "missing")
        self.assertEqual(evaluate([], False), "not_required")
        self.assertEqual(evaluate([review]), "approved")
        for changes in ({"commit_id": "b" * 40}, {"user": {"login": "other"}}, {"state": "DISMISSED"},
                        {"state": "COMMENTED"}):
            self.assertEqual(evaluate([{**review, **changes}]), "missing")
        self.assertEqual(evaluate([review, {**review, "state": "CHANGES_REQUESTED", "id": 2}]), "missing")

    def test_scan_redacts_filename_and_contents_and_checks_binary(self):
        token = b"ghp_" + b"s" * 36
        path = "public/" + token.decode() + ".png"
        hits = []
        record(hits, path, inspect_blob(path, b"\x89PNG\x00" + token))
        self.assertTrue(hits)
        self.assertNotIn(token.decode(), json.dumps(hits))
        self.assertNotIn(path, json.dumps(hits))

    def test_backup_markers_and_nested_patch(self):
        for path, data in [("public/.env.production", b""), ("public/x.webp", b"PGDMP\x01"),
                           ("a/backup/site", b"data"), ("backups/.env.example", b""), ("public/a.jpg", b"PK\x03\x04"),
                           ("change.patch", b"+++ b/protected-backup/customer.dump\n")]:
            with self.subTest(path=path):
                self.assertTrue(inspect_blob(path, data))
        self.assertFalse(inspect_blob(".env.example", b"AUTH_SECRET=${AUTH_SECRET}\n"))
        self.assertTrue(inspect_blob(".env.example", b"AUTH_SECRET=" + b"x" * 32))
