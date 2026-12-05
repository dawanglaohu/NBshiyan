"""Collect E-105 evidence. Run from a checkout with Git history and authenticated read access."""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scan import ROOT, git, scan_diff, scan_release

REPO = "dawanglaohu/NBshiyan"
WEB = "https://github.com/" + REPO
SOURCE = "docs/PackJoyU-开发文档/_run/publication-status.json"
# The S1 inventory contains these seven PRs. Missing rows must survive as unmet evidence.
WITNESSES = {
    386: "docs/content/articles/cmyk-vs-pantone-packaging.md",
    387: "src/lib/seo/jsonld/product.ts",
    388: "src/components/admin/users/EnrollLinkPanel.tsx",
    389: "src/lib/seo/indexnow.ts",
    390: "docs/translations/recovered-20261019/source-manifest.json",
    391: "src/components/cms/cmsPages.tsx",
    392: "src/app/api/sanity/revalidate/route.ts",
}
WORKFLOW = ".github/workflows/security-review.yml"
POLICY_BLOB = "865b9a817606ec16396301a4e4c04ea67ba4cc26"
# Applies only to the verified Git blob above. A changed workflow requires a fresh path-policy review.
SENSITIVE = re.compile(r"^(?:package\.json$|pnpm-lock\.yaml$|\.github/|src/middleware\.ts$|"
                       r"src/app/api/|src/lib/server/|security-headers\.ts$|next\.config\.ts$|"
                       r"prisma/|patches/|public/(?:draco|basis)/|pnpm-workspace\.yaml$|\.npmrc$)")
REQUIRED = {("CI", "build-and-audit"), ("CI", "e2e"), ("security-review", "gate")}
ERRORS = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def gh(*args):
    return subprocess.run(["gh", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          check=True, timeout=90).stdout


def oid(*args):
    value = git(*args).decode("ascii").strip()
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("missing-git-oid")
    return value


def source_issues(source, live):
    return [code for field, code in [("headRefOid", "source-head-mismatch"), ("baseRefName", "source-base-mismatch"),
                                     ("headRefName", "source-branch-mismatch")]
            if not source.get(field) or source[field] != live.get(field)]


def check_results(runs):
    seen, evidence, unmet = set(), [], []
    for run in runs:
        pair = (run.get("workflowName"), run.get("name"))
        seen.add(pair)
        passed = (run.get("status") == "COMPLETED" and run.get("conclusion") == "SUCCESS"
                  if pair[0] else run.get("state") == "SUCCESS")
        # Store only the known workflow labels and GitHub job links, never third-party status URLs.
        row = {"check": "/".join(pair) if pair in REQUIRED else "other",
               "result": (run.get("conclusion") or run.get("state") or run.get("status") or "UNKNOWN")}
        url = run.get("detailsUrl") or ""
        if re.fullmatch(re.escape(WEB) + r"/actions/runs/\d+/job/\d+", url):
            row["url"] = url
        evidence.append(row)
        if not passed and "nonpassing-check" not in unmet:
            unmet.append("nonpassing-check")
    if REQUIRED - seen:
        unmet.append("required-check-absent")
    if len(runs) >= 100:
        unmet.append("check-pagination-unverified")
    return evidence, unmet


def check_approval(required, reviewer, head, reviews):
    if required is None:
        return "policy-unverified"
    if not required:
        return "not_required"
    if not reviewer:
        return "reviewer-unverified"
    decisions = [r for r in reviews if r["user"]["login"] == reviewer and r["commit_id"] == head
                 and r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")]
    if decisions and max(decisions, key=lambda r: r["id"])["state"] == "APPROVED":
        return "approved"
    return "missing"


def reuse_witness(number, revision, diff_base, head, paths):
    path = WITNESSES.get(number)
    if path not in paths:
        raise ValueError("missing-candidate-witness")
    commits = set(git("rev-list", f"{diff_base}..{head}").splitlines())
    blame = git("blame", "--incremental", revision, "--", path)
    lines = sum(int(count) for commit, count in re.findall(rb"(?m)^([0-9a-f]{40}) \d+ \d+ (\d+)$", blame)
                if commit in commits)
    return {"path": path, "url": f"{WEB}/blob/{revision}/{path}", "linesFromCandidate": lines}


def audit_pr(number, source, revision, reviewer):
    url = f"{WEB}/pull/{number}"
    issues = []
    row = {"number": number, "queriedAt": utc(), "url": url, "recordedHead": source.get("headRefOid"),
           "recordedBaseRef": source.get("baseRefName"), "recordedHeadRef": source.get("headRefName"),
           "filesUrl": url + "/files", "checksUrl": url + "/checks",
           "reviewsUrl": f"https://api.github.com/repos/{REPO}/pulls/{number}/reviews", "unmet": issues}
    if source.get("url") != url:
        issues.append("source-record-missing-or-wrong-repository")
    # First-parent merge provenance also identifies the integrated delta when the PR API is unavailable.
    try:
        merge = oid("log", revision, "--first-parent", "-1", "--format=%H", f"--grep=^Merge pull request #{number} ")
        parent = oid("rev-parse", merge + "^1")
        integrated_head = oid("rev-parse", merge + "^2")
        landed, _ = scan_diff(parent, merge)
        row.update(mergeCommit=merge, integratedHead=integrated_head, integratedDiff=landed)
        if landed["findings"]:
            issues.append("integrated-diff-findings")
    except ERRORS:
        issues.append("integrated-diff-unverified")

    fields = ("number,state,isDraft,headRefName,headRefOid,headRepository,baseRefName,baseRefOid,"
              "mergeCommit,changedFiles,statusCheckRollup,reviewDecision")
    try:
        live = json.loads(gh("pr", "view", str(number), "--repo", REPO, "--json", fields))
        head, base = live["headRefOid"], live["baseRefOid"]
        if not all(re.fullmatch("[0-9a-f]{40}", val) for val in (head, base)):
            raise ValueError("missing-refs")
        issues.extend(source_issues(source, live))
        if ((live["headRepository"] or {}).get("nameWithOwner") != REPO or live["number"] != number):
            issues.append("pr-repository-unverified")
        if (live["state"] != "MERGED" or (live["mergeCommit"] or {}).get("oid") != row.get("mergeCommit")
                or head != row.get("integratedHead")):
            issues.append("reuse-ancestry-unverified")
        checks, gaps = check_results(live["statusCheckRollup"])
        issues.extend(gaps)
        if live["reviewDecision"] in ("CHANGES_REQUESTED", "REVIEW_REQUIRED"):
            issues.append("outstanding-pr-review")
        row.update(head=head, base=base, baseRef=live["baseRefName"], headRef=live["headRefName"],
                   state=live["state"], isDraft=live["isDraft"], checks=checks)
    except ERRORS:
        issues.append("live-pr-unverified")
        return row

    required = None
    paths = []
    try:
        diff_base = oid("merge-base", base, head)
        delta, paths = scan_diff(diff_base, head)
        row["prDiff"] = delta
        if delta["findings"]:
            issues.append("pr-diff-findings")
        data = gh("api", "--paginate", f"repos/{REPO}/pulls/{number}/files?per_page=100",
                  "--jq", ".[] | {filename,status,previous_filename} | @json")
        files = [json.loads(line) for line in data.splitlines()]
        filenames = {f["filename"] for f in files}
        # GitHub's historical gate evaluated filename only. The local blob scan includes both ends of a rename.
        endpoints = filenames | {f["previous_filename"] for f in files if f["status"] == "renamed"}
        complete = len(filenames) == len(files) == live["changedFiles"] and endpoints == set(paths)
        if not complete:
            issues.append("pr-file-inventory-unverified")
        policy = oid("rev-parse", f"{base}:{WORKFLOW}")
        if policy != POLICY_BLOB:
            raise ValueError("unknown-approval-policy")
        sensitive = sum(bool(SENSITIVE.search(p)) for p in filenames)
        if complete:
            required = sensitive > 0
        row.update(policyUrl=f"{WEB}/blob/{base}/{WORKFLOW}", githubFileCount=len(files), sensitivePaths=sensitive)
    except ERRORS:
        issues.append("pr-diff-or-policy-unverified")
    try:
        if not paths:
            raise ValueError("missing-pr-paths")
        row["reuseWitness"] = reuse_witness(number, revision, diff_base, head, paths)
        if not row["reuseWitness"]["linesFromCandidate"]:
            issues.append("no-surviving-source-lines-in-witness")
    except ERRORS:
        issues.append("reuse-witness-unverified")
    try:
        data = gh("api", "--paginate", f"repos/{REPO}/pulls/{number}/reviews?per_page=100",
                  "--jq", '.[] | {id,state,commit_id,user:{login:.user.login}} | @json')
        reviews = [json.loads(line) for line in data.splitlines()]
        status = check_approval(required, reviewer, head, reviews)
        exact = [r for r in reviews if r["commit_id"] == head and r["user"]["login"] == reviewer]
        row["approval"] = {"status": status, "reviewsRead": len(reviews),
                           "headReviewStates": dict(Counter(r["state"] for r in reviews if r["commit_id"] == head)),
                           "reviewerHeadReviews": [
            {"state": r["state"], "url": f"{url}#pullrequestreview-{int(r['id'])}"} for r in exact]}
        if status not in ("approved", "not_required"):
            issues.append("required-approval-" + status)
    except ERRORS:
        issues.append("live-reviews-unverified")
    return row


def collect(revision):
    issues = []
    start = utc()
    sources, recorded_at = {}, None
    try:
        snapshot = json.loads(git("show", revision + ":" + SOURCE))
        recorded_at = snapshot["checkedAt"]
        sources = {p["number"]: p for p in snapshot["pullRequests"]}
        if set(sources) != set(WITNESSES) or len(sources) != len(snapshot["pullRequests"]):
            issues.append("s1-inventory-changed")
    except ERRORS:
        issues.append("s1-inventory-unavailable")
    try:
        reviewer = gh("variable", "get", "SECURITY_REVIEWER_APP", "--repo", REPO).decode().strip()
        if not re.fullmatch(r"[a-zA-Z0-9-]+\[bot\]", reviewer):
            reviewer = None
    except ERRORS:
        reviewer = None
    rows = [audit_pr(n, sources.get(n, {}), revision, reviewer) for n in sorted(set(WITNESSES) | sources.keys())]
    try:
        release = scan_release(revision)
    except ERRORS:
        release = {"scope": "public/", "unmet": ["release-scan-unverified"]}
    blocked = bool(issues or release["unmet"] or any(r["unmet"] for r in rows))
    return {"task": "M7-T8", "startedAt": start, "finishedAt": utc(), "revision": revision,
            "sourceUrl": f"{WEB}/blob/{revision}/{SOURCE}", "sourceRecordedAt": recorded_at,
            "reviewerApp": reviewer, "candidates": rows, "releaseCopies": release, "unmet": issues,
            "evidenceStatus": "unmet" if blocked else "satisfied"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="origin/main", help="integrated release baseline")
    parser.add_argument("--output", type=Path, help="write UTF-8 JSON to this file")
    args = parser.parse_args()
    try:
        revision = oid("rev-parse", "--verify", "--end-of-options", args.revision + "^{commit}")
        report = collect(revision)
    except ERRORS:
        print("Source inventory or Git baseline unavailable; evidence incomplete.", file=sys.stderr)
        return 1
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as temp:
            temp_path = Path(temp.name)
        try:
            temp_path.write_bytes(payload.encode())
            os.replace(temp_path, args.output)
        finally:
            temp_path.unlink(missing_ok=True)
    else:
        sys.stdout.buffer.write(payload.encode())
    return 2 if report["evidenceStatus"] == "unmet" else 0


if __name__ == "__main__":
    sys.exit(main())
