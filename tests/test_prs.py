"""End-to-end tests of cudl. Upstream PRs: a feature's link to its PR, `pr status` (read with a fake
`gh`), and the guards before a push: private features, agent lines in what would be published."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # helpers.py, however the tests run
from helpers import CudlTest  # noqa: E402

FAKE_GH = r'''#!/usr/bin/env python3
"""A stand-in for gh: `gh api` answers from JSON fixtures by path (query dropped); every call is logged."""
import json, os, sys
d = os.environ["FAKE_GH"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps(args) + "\n")
if args[:1] != ["api"]:
    sys.exit("fake gh: only `gh api`")
full = [a for a in args[1:] if not a.startswith("-") and a != "GET"][-1]
path, _, query = full.partition("?")
path = path.strip("/")
since = dict(q.split("=", 1) for q in query.split("&") if "=" in q).get("since")
fixtures = json.load(open(os.path.join(d, "fixtures.json")))
if fixtures.get("__ratelimit__") or path in fixtures.get("__ratelimit_paths__", []):
    sys.stderr.write("gh: API rate limit exceeded for user (HTTP 403)\n")
    sys.exit(1)
if path not in fixtures:
    sys.stderr.write("gh: Not Found (HTTP 404)\n")
    sys.exit(1)
answer = fixtures[path]
paged = isinstance(answer, list) and answer and isinstance(answer[0], list) or path.endswith(("/check-runs", "/status")) and isinstance(answer, list)
if paged and "--paginate" not in args:  # one page only, as GitHub gives without pagination
    print(json.dumps(answer[0]))
    sys.exit(0)
if since and isinstance(answer, list):  # GitHub's `since`: updated at or after it
    answer = [[c for c in page if c.get("updated_at", "") >= since] if isinstance(page, list) else page for page in answer]
if "--paginate" in args:
    pages = answer if isinstance(answer, list) and answer and isinstance(answer[0], (list, dict)) and "--slurp" in args else [answer]
    print(json.dumps(pages if "--slurp" in args else answer))
else:
    print(json.dumps(answer))
'''


class TestPrs(CudlTest):
    def fake_gh(self, fixtures):
        d = self.root / "gh"
        d.mkdir(exist_ok=True)
        (d / "fixtures.json").write_text(json.dumps(fixtures))
        gh = d / "bin" / "gh"
        gh.parent.mkdir(exist_ok=True)
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        return {"FAKE_GH": str(d), "PATH": f"{gh.parent}:{os.environ['PATH']}"}

    def gh_calls(self):
        f = self.root / "gh" / "calls.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def test_pr_link_records_a_feature_s_pr(self):
        """`pr link` writes `.cudl/prs/<feature>.json` and commits it; a url that isn't a GitHub PR is
        refused; `--remove` takes the link out."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "notes/pr.md").write_text("The PR text.\n")
        self.cudl("commit", "-m", "the text", cwd=f)
        p = self.cudl("pr", "link", "-f", "f1", "alpha", "https://example.org/o/alpha/7", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7", "--push", "fork/fix-7",
                  "--text", "notes/pr.md", "--trailer", "Claude-Session: x")
        rec = json.loads((f / ".cudl/prs/f1.json").read_text())
        self.assertEqual(rec["alpha"], {"url": "https://github.com/o/alpha/pull/7", "push": "fork/fix-7",
                                        "text": "notes/pr.md"})
        self.assertIn("Claude-Session: x", self.git(f, "log", "-1", "--format=%B"))
        self.assertTrue(self.clean(f))
        self.cudl("pr", "link", "-f", "f1", "alpha", "--remove")
        self.assertEqual(json.loads((f / ".cudl/prs/f1.json").read_text()), {})

    def status_fixtures(self, head, base="dev"):
        return {
            "repos/o/alpha/pulls/7": {"state": "open", "draft": False, "merged": False, "title": "Fix the dial",
                                      "base": {"ref": base}, "head": {"sha": head, "ref": "f1",
                                                                      "repo": {"full_name": "me/alpha"}}},
            "repos/o/alpha/pulls/7/reviews": [[{"user": {"login": "ann"}, "state": "APPROVED"},
                                               {"user": {"login": "bob"}, "state": "CHANGES_REQUESTED"}],
                                              [{"user": {"login": "ann"}, "state": "COMMENTED", "body": ""},
                                               {"user": {"login": "bob"}, "state": "COMMENTED", "body": "rebase please",
                                                "submitted_at": "2026-11-01T00:00:00Z"}]],
            "repos/o/alpha/issues/7/comments": [[{"user": {"login": "cat"}, "created_at": "2026-11-01T00:00:00Z",
                                                  "updated_at": "2026-11-01T00:00:00Z", "body": "Looks good\nmore"}]],
            "repos/o/alpha/pulls/7/comments": [[]],
            f"repos/o/alpha/commits/{head}/check-runs": [{"total_count": 2, "check_runs": [
                {"name": "lint", "status": "completed", "conclusion": "success"},
                {"name": "unit", "status": "completed", "conclusion": "failure"}]}],
            f"repos/o/alpha/commits/{head}/status": [{"state": "failure", "statuses": [{"context": "ci/ok", "state": "success"}]},
                                                     {"state": "failure", "statuses": [{"context": "ci/x", "state": "failure"}]}],
            f"repos/o/alpha/commits/{base}/check-runs": [{"total_count": 1, "check_runs": [
                {"name": "unit", "status": "completed", "conclusion": "failure"}]}],
            f"repos/o/alpha/commits/{base}/status": [{"state": "success", "statuses": []}],
        }

    def test_pr_status_reads_the_pr_and_compares_it_with_the_lab(self):
        """`pr status`: state, each reviewer's latest review, comments since this clone last checked, the
        head's failing checks (and whether the base fails them too), the local branch against the head,
        whether the integration branch holds it. Only GETs."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        tip = self.work(f, "alpha", "x", "x\n", "the fix")
        self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7")
        env = self.fake_gh(self.status_fixtures(tip))
        out = self.cudl("pr", "status", "-f", "f1", env=env).stdout
        self.assertIn("Fix the dial", out)
        self.assertIn("open", out)
        self.assertIn("ann: approved", out)  # a later thread reply (a COMMENTED review) doesn't hide it
        self.assertIn("bob: changes requested", out)
        self.assertIn("rebase please", out)  # a review's own text
        self.assertIn("Looks good", out)
        self.assertIn("unit (fails on dev too)", out)
        self.assertIn("ci/x", out)
        self.assertNotIn("lint (", out)
        self.assertIn("the PR's head is this branch's", out)
        self.assertIn("dev doesn't hold it", out)
        for call in self.gh_calls():
            self.assertEqual(call[:3], ["api", "--method", "GET"], call)
            self.assertFalse({"-f", "-F", "--field", "--raw-field", "--input"} & set(call), call)
        # a second run: nothing new; and from main, the same link is found
        out = self.cudl("pr", "status", env=env).stdout
        self.assertIn("no new comments", out)
        self.assertIn("since this clone last checked (20", out)
        self.assertIn("f1", out)
        # seven new ones: every one is shown, since the place moves past them all
        fx = self.status_fixtures(tip)
        fx["repos/o/alpha/issues/7/comments"].append([{"user": {"login": f"u{i}"}, "created_at": f"2099-01-01T00:0{i}:00Z",
                                                       "updated_at": f"2099-01-01T00:0{i}:00Z", "body": f"note {i}"}
                                                      for i in range(1, 8)])
        out = self.cudl("pr", "status", "-f", "f1", env=self.fake_gh(fx)).stdout
        for i in range(1, 8):
            self.assertIn(f"note {i}", out)
        # the same link again: nothing to change, no error
        self.assertIn("already", self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7").stdout)

    def test_a_rate_limit_keeps_the_place_of_the_links_not_read(self):
        """A rate limit stops the run: the links read before it keep their new place, the one it stopped at
        keeps its old."""
        self.cudl("new", "f1", "-r", "alpha")
        self.cudl("new", "f2", "-r", "beta")
        self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7")
        self.cudl("pr", "link", "-f", "f2", "beta", "https://github.com/o/beta/pull/9")
        fx = self.status_fixtures("1" * 40)
        fx["__ratelimit_paths__"] = ["repos/o/beta/pulls/9"]
        p = self.cudl("pr", "status", env=self.fake_gh(fx), check=False)
        self.assertIn("rate limit", p.stderr)
        seen = json.loads((self.w / ".git/cudl-pr-seen.json").read_text())
        self.assertIn("https://github.com/o/alpha/pull/7", seen)
        self.assertNotIn("https://github.com/o/beta/pull/9", seen)

    def test_a_finished_feature_s_link_gets_its_state_only(self):
        """After the finish, a link is history: its state and whether the integration branch holds the head,
        no comparison with a branch that is gone, no comments or checks read."""
        self.cudl("new", "f1", "-r", "alpha")
        tip = self.work(self.w / "wt/f1", "alpha", "x", "x\n", "the fix")
        self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7")
        self.cudl("finish", "f1")
        out = self.cudl("pr", "status", env=self.fake_gh(self.status_fixtures(tip))).stdout
        self.assertIn("f1 (finished)", out)
        self.assertIn("dev holds it", out)
        self.assertNotIn("ahead", out)
        self.assertEqual([c[-1] for c in self.gh_calls()], ["repos/o/alpha/pulls/7"])

    def test_pr_status_says_what_it_can_t_know(self):
        """A head this clone doesn't have: the comparisons say unknown, not false; a rate limit stops the
        run without moving the comment cursor."""
        self.cudl("new", "f1", "-r", "alpha")
        self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7")
        env = self.fake_gh(self.status_fixtures("1" * 40))
        out = self.cudl("pr", "status", "-f", "f1", env=env).stdout
        self.assertIn("unknown", out)
        self.assertIn("fetch", out)
        env = self.fake_gh({"__ratelimit__": True})
        p = self.cudl("pr", "status", "-f", "f1", env=env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("rate limit", p.stderr)

    def test_a_private_feature_isn_t_finished_or_pushed(self):
        """`cudl private <f>` marks private work: finish refuses it (not --abandon), and so does push
        --feature, for it and for a feature stacked on it; `--off` lifts it."""
        self.cudl("new", "p", "-r", "alpha")
        self.work(self.w / "wt/p", "alpha", "p1", "1\n", "private work")
        self.cudl("new", "c", "--from", "p")
        self.cudl("private", "p")
        self.assertIn("private", self.cudl("ls").stdout)
        for args in (["finish", "p"], ["push", "--feature", "p", "--remote", "origin"],
                     ["push", "--feature", "c", "--remote", "origin"], ["finish", "--stack", "c"]):
            p = self.cudl(*args, check=False)
            self.assertNotEqual(p.returncode, 0, args)
            self.assertIn("private", p.stderr, args)
        self.cudl("private", "p", "--off")
        self.cudl("finish", "--stack", "c")

    def test_private_work_stays_private_through_an_abandon_and_a_code_base(self):
        """A child of a private parent that is abandoned keeps the mark (the code reviews); a feature whose
        code is based on a private feature's (`--base`) is held too; a new feature that only reuses a
        finished parent's name doesn't hold back that parent's old children."""
        self.cudl("new", "p", "-r", "alpha")
        self.work(self.w / "wt/p", "alpha", "p1", "1\n", "private work")
        self.cudl("new", "c", "--from", "p")
        self.cudl("new", "b", "-r", "beta", "-r", "alpha", "--base", "alpha=p")
        self.cudl("private", "p")
        p = self.cudl("push", "--feature", "b", "--remote", "origin", check=False)
        self.assertIn("private", p.stderr)
        self.cudl("finish", "p", "--abandon")
        p = self.cudl("push", "--feature", "c", "--remote", "origin", check=False)
        self.assertIn("private", p.stderr)
        # a public q, finished; its child d not yet synced; a new, private q
        self.cudl("new", "q", "-r", "beta")
        self.work(self.w / "wt/q", "beta", "q1", "1\n", "public work")
        self.cudl("new", "d", "--from", "q")
        self.cudl("finish", "q")
        self.cudl("new", "q", "-r", "beta")
        self.cudl("private", "q")
        p = self.cudl("push", "--feature", "d", "--remote", "origin", check=False)
        self.assertNotIn("private", p.stderr)

    def test_finish_refuses_agent_lines_before_it_merges(self):
        """A feature commit that says an agent wrote it is refused by finish, before the merge (where an
        amend is cheap), not only by the push after it (Fable's code review); ordinary co-authors and
        trailers that only look alike pass; a session trailer anywhere in the body counts."""
        self.cudl("new", "f1", "-r", "alpha")
        a = self.w / "wt/f1/code/alpha"
        for msg in ("one\n\nCo-Authored-By: Claude Shannon <claude@example.org>", "two\n\nPer-Session: 4 MiB"):
            self.git(a, "commit", "-q", "--allow-empty", "-m", msg)
        self.git(a, "commit", "-q", "--allow-empty", "-m", "three\nClaude-Session: https://claude.ai/code/session_x\n\nmore text")
        self.cudl("commit", "-m", "pins", cwd=self.w / "wt/f1")
        p = self.cudl("finish", "f1", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(self.head(a)[:10], p.stderr)
        self.assertNotIn(self.git(a, "rev-parse", "HEAD~1")[:10], p.stderr)
        self.assertTrue((self.w / "wt/f1").is_dir())

    def test_push_refuses_agent_lines_in_what_it_would_publish(self):
        """`cudl push` reads the commits each branch would publish (on no remote-tracking branch): a session
        trailer, a Co-Authored-By naming an agent, or a session link refuses it, dry run included, naming
        the commit; a subject that only talks about trailers passes; a linked PR text with a session line
        stops `push --feature` too."""
        a = self.w / "code/alpha"
        (a / "x").write_text("x\n")
        self.git(a, "add", "x")
        self.git(a, "commit", "-q", "-m", "Reject `Claude-Session:` trailers in published commits")
        self.cudl("commit", "-m", "pin")
        self.assertIn("git -C", self.cudl("push", "--remote", "origin").stdout)
        for msg in ("fix\n\nClaude-Session: https://claude.ai/code/session_x",
                    "fix\n\nCo-Authored-By: Claude <noreply@anthropic.com>",
                    "fix\n\nhttps://claude.ai/code/session_abc"):
            self.git(a, "commit", "-q", "--allow-empty", "-m", msg)
            p = self.cudl("push", "--remote", "origin", check=False)
            self.assertNotEqual(p.returncode, 0, msg)
            self.assertIn(self.head(a)[:10], p.stderr, msg)
            self.git(a, "reset", "-q", "--hard", "HEAD~1")
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "notes/pr.md").write_text("The fix.\n\nhttps://claude.ai/code/session_abc\n")
        self.cudl("commit", "-m", "the text", cwd=f)
        self.cudl("pr", "link", "-f", "f1", "alpha", "https://github.com/o/alpha/pull/7", "--text", "notes/pr.md")
        p = self.cudl("push", "--feature", "f1", "--remote", "origin", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("notes/pr.md", p.stderr)


if __name__ == "__main__":
    unittest.main()
