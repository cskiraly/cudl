"""End-to-end tests of cudl. Working in a feature: new, take, commit at both levels, squash,
sync, open, push, status and ls."""

import json
import os
import shlex
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # helpers.py, however the tests run
from helpers import CUDL, CudlTest  # noqa: E402


class TestFeatures(CudlTest):
    def test_new_feature_layout(self):
        self.cudl("new", "f1", "-r", "alpha", "--goal", "try it")
        f = self.w / "wt/f1"
        self.assertEqual(self.branch(f), "feat/f1")
        self.assertEqual(self.branch(f / "code/alpha"), "f1")
        self.assertIsNone(self.branch(f / "code/beta"))  # pinned
        self.assertEqual(self.head(f / "code/beta"), self.pin(self.w, "code/beta"))
        self.assertTrue(self.clean(f))
        self.assertIn("try it", (f / "handoff/f1.md").read_text())
        local = json.loads((f / ".claude/settings.local.json").read_text())
        self.assertEqual(local["autoMemoryDirectory"], str(self.w / "memory"))
        self.assertEqual(local["plansDirectory"], "plans")
        # one object store: the feature's code worktree belongs to the main submodule's repository
        common = self.git(f / "code/alpha", "rev-parse", "--path-format=absolute", "--git-common-dir")
        self.assertEqual(Path(common), self.w / ".git/modules/alpha")

    def test_commit_both_levels(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/alpha/README").write_text("changed\n")
        (f / "notes/n.md").write_text("why\n")
        out = self.cudl("commit", "-a", "-m", "alpha=alpha: change", "-m", "lab=notes: why", cwd=f / "code/alpha").stdout
        self.assertIn("alpha:", out)
        self.assertEqual(self.git(f / "code/alpha", "log", "-1", "--format=%s"), "alpha: change")
        self.assertEqual(self.git(f, "log", "-1", "--format=%s"), "notes: why")
        self.assertIn(f"Code: alpha f1 {self.head(f / 'code/alpha')[:10]}", self.git(f, "log", "-1", "--format=%B"))
        self.assertEqual(self.pin(f, "code/alpha"), self.head(f / "code/alpha"))
        self.assertTrue(self.clean(f))
        # the main lab and its checkout did not move
        self.assertEqual(self.branch(self.w / "code/alpha"), "dev")
        self.assertNotEqual(self.head(self.w / "code/alpha"), self.head(f / "code/alpha"))
        self.assertTrue(self.clean(self.w))

    def test_commit_takes_a_pinned_repo_with_work_in_it(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/alpha/README").write_text("a\n")
        (f / "code/beta/README").write_text("b\n")
        out = self.cudl("commit", "-a", "-m", "both", cwd=f).stdout
        self.assertIn("beta: was pinned; now on branch f1", out)
        self.assertEqual(self.branch(f / "code/beta"), "f1")
        self.assertEqual(self.git(f / "code/beta", "log", "-1", "--format=%s"), "both")
        self.assertTrue(self.clean(f))
        # a repo on some other branch is still refused (finish recognises work by branch name)
        self.git(f / "code/alpha", "switch", "-q", "-c", "elsewhere")
        (f / "code/alpha/README").write_text("c\n")
        p = self.cudl("commit", "-a", "-m", "x", cwd=f, check=False)
        self.assertIn("alpha is on elsewhere, expected f1", p.stderr)

    def test_memory_committed_on_main_from_feature(self):
        self.cudl("new", "f1")
        f = self.w / "wt/f1"
        (self.w / "memory/lesson.md").write_text("---\nname: lesson\n---\nx\n")
        (f / "notes/n.md").write_text("n\n")
        out = self.cudl("commit", "-m", "notes", cwd=f).stdout
        self.assertIn("memory: committed on main", out)
        self.assertEqual(self.git(self.w, "log", "-1", "--format=%s"), "memory: from f1")
        self.assertTrue(self.clean(self.w))

    def test_sync_moves_pinned_repos(self):
        self.cudl("new", "f1", "-r", "alpha")
        self.cudl("new", "f2", "-r", "beta")
        (self.w / "wt/f2/code/beta/x").write_text("x\n")
        self.cudl("commit", "-A", "-m", "beta x", cwd=self.w / "wt/f2")
        self.cudl("finish", "f2")
        f1 = self.w / "wt/f1"
        self.cudl("sync", cwd=f1)
        self.assertEqual(self.head(f1 / "code/beta"), self.pin(self.w, "code/beta"))
        self.assertIsNone(self.branch(f1 / "code/beta"))
        self.assertTrue(self.clean(f1))

    def test_open_agent(self):
        self.cudl("new", "f1")
        clear = 'env -u CLAUDE_CODE_SESSION_ID -u CODEX_THREAD_ID -u CUDL_SESSION_ID -u CLAUDECODE -u CLAUDE_CODE_CHILD_SESSION'
        sh = {"SHELL": "/bin/sh"}
        self.assertTrue(self.cudl("open", "f1", "--agent", "codex", "--print").stdout.strip().endswith(f"&& {clear} codex"))
        self.assertTrue(self.cudl("open", "f1", "--print").stdout.strip().endswith(f"&& {clear} claude"))
        # a command of several parts runs whole under the cleared environment, by your shell
        line = self.cudl("open", "f1", "--print", "-c", "echo $CUDL_SESSION_ID-; echo $CLAUDE_CODE_SESSION_ID-", env=sh).stdout
        out = self.sh("sh", "-c", line, env={"CUDL_SESSION_ID": "x", "CLAUDE_CODE_SESSION_ID": "y"}).stdout
        self.assertEqual(out, "-\n-\n")

    # --- a helper, not a gatekeeper ---

    def test_push_a_feature_to_a_fork(self):
        self.cudl("new", "f1", "-r", "alpha")
        self.work(self.w / "wt/f1", "alpha", "x", "x\n", "x")
        fork = self.root / "fork.git"
        self.git(self.root, "init", "-q", "--bare", str(fork))
        self.git(self.w / "code/alpha", "remote", "add", "fork", str(fork))
        out = self.cudl("push", "--feature", "f1", "--remote", "fork").stdout
        self.assertIn("push --no-follow-tags fork f1", out)
        self.assertIn("dry run", out)
        self.cudl("push", "--feature", "f1", "--remote", "fork", "--yes")
        self.assertEqual(self.git(fork, "rev-parse", "f1"), self.head(self.w / "wt/f1/code/alpha"))
        self.assertEqual(self.git(fork, "for-each-ref", "refs/cudl"), "")  # keep refs stay home

    def test_signing_failures_are_explained(self):
        (self.w / "notes/n.md").write_text("n\n")
        env = {"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "commit.gpgsign", "GIT_CONFIG_VALUE_0": "true",
               "GIT_CONFIG_KEY_1": "gpg.format", "GIT_CONFIG_VALUE_1": "ssh",
               "GIT_CONFIG_KEY_2": "user.signingkey", "GIT_CONFIG_VALUE_2": str(self.root / "nokey.pub"),
               "SSH_AUTH_SOCK": ""}
        p = self.cudl("commit", "-m", "n", env=env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("commit signing is on (ssh", p.stderr)
        self.assertIn("SSH_AUTH_SOCK is not set", p.stderr)

    # --- a helper, not a gatekeeper: the code review ---

    def test_commit_lab_paths_leaves_other_staged_files_alone(self):
        (self.w / "notes/a.md").write_text("a\n")
        (self.w / "notes/b.md").write_text("b\n")
        self.git(self.w, "add", "notes/b.md")  # someone else's staged work
        self.cudl("commit", "--lab", "notes/a.md", "-m", "only a")
        self.assertEqual(self.git(self.w, "show", "--name-only", "--format=", "HEAD").split(), ["notes/a.md"])
        self.assertIn("A  notes/b.md", self.git(self.w, "status", "--porcelain"))

    def test_commit_retry_records_pins_of_earlier_code_commits(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/alpha/x").write_text("x\n")
        self.git(f / "code/alpha", "add", "-A")
        self.git(f / "code/alpha", "commit", "-q", "-m", "code committed, lab not")
        (f / "notes/n.md").write_text("n\n")
        self.cudl("commit", "--lab", "notes/n.md", "-m", "retry", cwd=f)
        self.assertEqual(self.pin(f, "code/alpha"), self.head(f / "code/alpha"))

    def test_push_an_older_feature_after_adding_a_repo(self):
        self.cudl("new", "f1", "-r", "alpha")
        self.cudl("add", "gamma", str(self.upstream("gamma", "main")))
        out = self.cudl("push", "--feature", "f1", "--remote", "origin").stdout  # gamma isn't in f1: no crash
        self.assertIn("alpha", out)
        self.assertIn("push --no-follow-tags origin f1", out)
        self.assertNotIn("gamma", out)

    # --- a helper, not a gatekeeper: the review's second pass ---

    def test_commit_lab_leaves_a_hand_staged_pin(self):
        b = self.w / "code/beta"
        (b / "y").write_text("y\n")
        self.git(b, "add", "-A")
        self.git(b, "commit", "-q", "-m", "y1")
        staged = self.head(b)
        self.git(self.w, "add", "code/beta")  # the pin staged by hand at y1
        (b / "y").write_text("y2\n")
        self.git(b, "commit", "-q", "-am", "y2")  # the checkout moves on
        (self.w / "notes/n.md").write_text("n\n")
        self.cudl("commit", "--lab", "notes/n.md", "-m", "note only")
        self.assertIn(staged, self.git(self.w, "diff", "--cached", "--raw", "--no-abbrev", "--", "code/beta"))
        self.assertNotEqual(self.pin(self.w, "code/beta"), self.head(b))

    # --- pin retention, squash, stacked features ---

    def test_squash(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        for i in range(3):
            self.work(f, "alpha", f"x{i}", f"{i}\n", f"step {i}")
        p = self.cudl("squash", cwd=self.w, check=False)
        self.assertIn("squash works in a feature", p.stderr)
        self.cudl("squash", cwd=f)
        a = f / "code/alpha"
        self.assertEqual(self.git(a, "rev-list", "--count", "dev..f1"), "1")
        body = self.git(a, "log", "-1", "--format=%B", "f1")
        self.assertTrue(body.startswith("step 0"))
        self.assertIn("- step 2", body)
        self.assertEqual(sorted(self.git(a, "ls-tree", "--name-only", "f1").split()), ["README", "x0", "x1", "x2"])
        self.assertEqual(self.pin(f, "code/alpha"), self.head(a))
        self.assertTrue(self.clean(f))
        self.gc()
        self.cudl("keep", "--check")
        self.assertIn("nothing to squash", self.cudl("squash", cwd=f).stdout)

    def test_squash_refuses_published_and_dirty(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        self.work(f, "alpha", "x0", "0\n", "step 0")
        self.work(f, "alpha", "x1", "1\n", "step 1")
        a = f / "code/alpha"
        # published on a remote with no upstream configured, like the pilot's fork
        fork = self.root / "fork.git"
        self.git(self.root, "init", "-q", "--bare", str(fork))
        self.git(a, "remote", "add", "fork", str(fork))
        self.git(a, "push", "-q", "fork", "f1")
        self.git(a, "fetch", "-q", "fork")
        p = self.cudl("squash", cwd=f, check=False)
        self.assertIn("already on fork/f1", p.stderr)
        self.assertEqual(self.git(a, "rev-list", "--count", "dev..f1"), "2")
        (a / "x1").write_text("dirty\n")
        p = self.cudl("squash", "--force", cwd=f, check=False)
        self.assertIn("uncommitted changes", p.stderr)

    def test_ls_and_status(self):
        self.cudl("new", "f1", "-r", "alpha")
        out = self.cudl("ls").stdout
        self.assertIn("f1", out)
        self.assertIn("pinned", out)
        out = self.cudl("status", cwd=self.w / "wt/f1").stdout
        self.assertIn("alpha: f1, +0/-0 vs dev", out)

    # --- the live checks' fixes ---

    def test_feature_option_after_the_command(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/alpha/x").write_text("x\n")
        self.cudl("commit", "-A", "-f", "f1", "-m", "x")  # from the main lab
        self.assertEqual(self.git(f / "code/alpha", "log", "-1", "--format=%s"), "x")
        self.assertTrue(self.clean(f))
        self.assertIn("[lab branch feat/f1]", self.cudl("status", "-f", "f1").stdout)
        self.cudl("sync", "-f", "f1")
        self.cudl("-f", "f1", "sync", "-f", "f1")  # the same feature both ways is fine
        p = self.cudl("-f", "main", "status", "-f", "f1", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("-f main and -f f1", p.stderr)
        # no abbreviations: the permission rules match text, and `--forc` must not pass for --force
        p = self.cudl("sync", "-f", "f1", "--rebase", "--forc", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--forc", p.stderr)
        # cudl's own hints teach the form the rules allow
        self.assertNotRegex(CUDL.read_text(), r"cudl -f [<{]")

    # --- review 2 of the live-check fixes ---

    def test_open_print_uses_your_shell(self):
        self.cudl("new", "f1")
        line = self.cudl("open", "f1", "--print", "-c", "source /dev/null && echo sourced", env={"SHELL": "/bin/bash"}).stdout
        self.assertEqual(self.sh("sh", "-c", line).stdout, "sourced\n")

    # --- review 3 of the live-check fixes ---

    def test_commit_with_lab_paths_doesnt_link_a_running_log(self):
        self.session("session-start", "b0b0b0b0-1", self.w)  # running in main, its log untracked
        (self.w / "notes/n.md").write_text("n\n")
        self.cudl("commit", "--lab", "notes/n.md", "-m", "n")
        self.assertNotIn("b0b0b0b0", self.sh("git", "show", "HEAD:journal/INDEX.md").stdout)
        self.assertIn("?? journal/sessions/", self.sh("git", "status", "--porcelain").stdout)

    # --- review 4 of the live-check fixes ---

    def test_commit_lab_journal_after_a_rename_and_a_deletion(self):
        for sid in ("de1e7e00-1", "de1e7e01-2"):
            self.session("session-start", sid, self.w)
            self.session("session-end", sid, self.w)
        sessions = self.w / "journal/sessions"
        gone = next(sessions.glob("*-de1e7e00.md"))
        moved = next(sessions.glob("*-de1e7e01.md"))
        self.git(self.w, "rm", "-q", str(gone))
        self.git(self.w, "mv", str(moved), str(sessions / "2026-01-01-main-de1e7e01.md"))
        self.cudl("commit", "--lab", "journal/sessions", "-m", "tidy the journal")
        index = self.sh("git", "show", "HEAD:journal/INDEX.md").stdout
        self.assertNotIn(gone.name, index)
        self.assertNotIn(moved.name, index)
        self.assertIn("2026-01-01-main-de1e7e01.md", index)

    # --- worktree exits, notices, the memory index ---

    def test_commit_lab_records_a_removal_git_rm_made(self):
        sid = "f5f50000-1"
        self.session("session-start", sid, self.w)
        self.session("session-end", sid, self.w)
        rel = str(next((self.w / "journal/sessions").glob("*-f5f50000*.md")).relative_to(self.w))
        self.git(self.w, "rm", "-q", rel)
        self.cudl("commit", "--lab", rel, "-m", "journal: drop an empty log")
        self.assertNotIn(rel, self.git(self.w, "ls-files", "journal/sessions"))
        self.assertNotIn("f5f50000", self.sh("git", "show", "HEAD:journal/INDEX.md").stdout)
        self.assertTrue(self.clean(self.w))
        # a name that is nowhere is refused before anything is committed
        (self.w / "code/alpha/README").write_text("staged\n")
        self.git(self.w / "code/alpha", "add", "README")
        before = self.head(self.w / "code/alpha")
        p = self.cudl("commit", "--lab", "notes/nothing.md", "-m", "x", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--lab notes/nothing.md: no such path", p.stderr)
        self.assertEqual(self.head(self.w / "code/alpha"), before)

    # --- a feature's base is a local branch ---

    def test_new_takes_only_a_local_branch_as_base(self):
        a = self.w / "code/alpha"
        p = self.cudl("new", "f1", "-r", "alpha", "--base", "alpha=origin/dev", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("origin/dev is a remote-tracking branch", p.stderr)
        self.assertIn(f"git -C {a} branch <name> origin/dev", p.stderr)
        for name in ("nosuch", "dev~0"):  # a revision expression isn't a branch either
            p = self.cudl("new", "f1", "-r", "alpha", "--base", f"alpha={name}", check=False)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(f"alpha has no branch {name}", p.stderr)
        # refused before anything was written
        self.assertFalse((self.w / "wt/f1").exists())
        self.assertEqual(self.git(self.w, "branch", "--list", "feat/f1"), "")
        self.assertEqual(self.git(a, "branch", "--list", "f1"), "")
        # the local branch it suggests works, and the feature follows it
        self.git(a, "branch", "upstream", "origin/dev")
        self.cudl("new", "f1", "-r", "alpha", "--base", "alpha=upstream")
        self.assertEqual(self.git(a, "config", "branch.f1.cudlbase"), "upstream")
        self.cudl("sync", "-f", "f1")

    def test_take_takes_only_a_local_branch_as_base(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        p = self.cudl("take", "beta", "--base", "origin/main", cwd=f, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("origin/main is a remote-tracking branch", p.stderr)
        self.assertIsNone(self.branch(f / "code/beta"))  # still pinned
        self.cudl("take", "beta", "--base", "main", cwd=f)
        self.assertEqual(self.branch(f / "code/beta"), "f1")

    def test_sync_and_finish_explain_a_base_that_isnt_a_local_branch(self):
        """An older cudl took `--base <repo>=origin/<branch>`; after an upgrade such a feature couldn't
        sync, and the message didn't say why. Both sync and finish now say what to do."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/alpha/README").write_text("work\n")
        self.cudl("commit", "-f", "f1", "-a", "-m", "work")
        for base, why in (("origin/dev", "origin/dev is a remote-tracking branch"),
                          ("dev~0", "alpha has no branch dev~0")):  # as an older cudl could record them
            self.git(f / "code/alpha", "config", "branch.f1.cudlbase", base)
            for args in (("sync", "-f", "f1"), ("finish", "f1")):
                p = self.cudl(*args, check=False)
                self.assertNotEqual(p.returncode, 0, args)
                self.assertIn(why, p.stderr, args)
                self.assertIn("cudl reparent -f f1 --base alpha=<branch>", p.stderr, args)
                self.assertNotIn("Traceback", p.stderr, args)
        self.assertTrue(f.is_dir())
        # the repair it names
        self.cudl("reparent", "-f", "f1", "--base", "alpha=dev")
        self.assertEqual(self.git(f / "code/alpha", "config", "branch.f1.cudlbase"), "dev")
        self.cudl("sync", "-f", "f1")
        self.cudl("finish", "f1")
        self.assertFalse(f.exists())

    # --- what the labs reported ---

    def test_a_repo_main_added_later_is_checked_out_in_the_feature(self):
        """A lab's feedback: a repo added to main after a feature was made came in with the feature's sync
        as an empty directory, and `take` ran git there, which found the lab around it and refused."""
        for n in ("f1", "f2", "f3"):
            self.cudl("new", n, "-r", "alpha")
        self.cudl("add", "gamma", str(self.upstream("gamma", "main")))
        f1 = self.w / "wt/f1"
        out = self.cudl("sync", "-f", "f1").stdout
        self.assertIn("gamma: checked out", out)
        g = f1 / "code/gamma"
        self.assertEqual(self.head(g), self.pin(f1, "code/gamma"))
        self.assertIsNone(self.branch(g))  # pinned, as `new` leaves a repo the feature doesn't own
        self.cudl("take", "gamma", cwd=f1)
        self.assertEqual(self.branch(g), "f1")
        # f2 and f3 took main's lab in as an older cudl did, leaving the directory empty: take and sync
        # check it out
        for n in ("f2", "f3"):
            self.git(self.w / "wt" / n, "merge", "-q", "--no-edit", "main")
            self.assertEqual(list((self.w / "wt" / n / "code/gamma").iterdir()), [])
        # --base is checked in gamma, not in the lab git finds around an empty directory (the code review)
        self.git(self.w / "code/gamma", "branch", "only-code")
        p = self.cudl("take", "gamma", "--base", "feat/f1", cwd=self.w / "wt/f2", check=False)  # the lab's
        self.assertIn("gamma has no branch feat/f1", p.stderr)
        self.cudl("take", "gamma", "--base", "only-code", cwd=self.w / "wt/f2")
        self.assertEqual(self.branch(self.w / "wt/f2/code/gamma"), "f2")
        self.assertEqual(self.git(self.w / "wt/f2/code/gamma", "config", "branch.f2.cudlbase"), "only-code")
        self.assertIn("gamma: checked out", self.cudl("sync", "-f", "f3").stdout)
        self.assertEqual(self.head(self.w / "wt/f3/code/gamma"), self.pin(self.w / "wt/f3", "code/gamma"))

    def test_new_from_a_parent_without_a_repo_main_added_since(self):
        """A lab's feedback: `new --from` stopped at 'invalid reference: HEAD:code/<repo>' for a repo main
        added after the parent was made, leaving the branches made and no handoff."""
        self.cudl("new", "p", "-r", "alpha")
        self.cudl("add", "gamma", str(self.upstream("gamma", "main")))
        c = self.w / "wt/c"
        out = self.cudl("new", "c", "--from", "p")
        self.assertIn("gamma", out.stderr)  # says it comes in later
        self.assertTrue((c / "handoff/c.md").exists())
        self.assertTrue(self.clean(c))
        self.assertNotIn("code/gamma", self.git(c, "ls-tree", "--name-only", "HEAD", "code/"))
        self.cudl("sync", "-f", "p")
        self.assertIn("gamma: checked out", self.cudl("sync", "-f", "c").stdout)
        self.assertEqual(self.head(c / "code/gamma"), self.pin(self.w, "code/gamma"))
        # asked for by name, it's refused before anything is made (it would be an embedded repo, with no
        # .gitmodules entry); --all leaves it out
        self.cudl("new", "q", "-r", "alpha")
        self.cudl("add", "delta", str(self.upstream("delta", "main")))
        p = self.cudl("new", "c2", "--from", "q", "-r", "alpha,delta", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("delta isn't in q's lab yet", p.stderr)
        self.assertFalse((self.w / "wt/c2").exists())
        self.assertFalse(self.git(self.w, "branch", "--list", "feat/c2"))
        self.assertFalse(self.git(self.w / "code/alpha", "branch", "--list", "c2"))
        self.cudl("new", "c3", "--from", "q", "--all")
        self.assertFalse((self.w / "wt/c3/code/delta").exists())
        self.assertEqual(self.branch(self.w / "wt/c3/code/alpha"), "c3")

    # --- the pin of a repo a feature doesn't own follows what it merges (a lab's feedback: finishes
    # put main's older pin back) ---

    def stale_pin(self, f):
        """f's branch holds main's older pin of beta, as an older cudl's commit after a lab conflict in its
        sync left it; returns (old, new)."""
        old = self.pin(f, "code/beta")
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        self.cudl("sync", cwd=f)
        self.git(f / "code/beta", "checkout", "-q", "--detach", old)
        self.git(f, "add", "code/beta")
        self.git(f, "commit", "-q", "-m", "an older cudl's merge")
        return old, new

    def conflict(self, f, name="x"):
        """The same lab file changed in f and in main: the next lab merge stops."""
        (f / f"notes/{name}.md").write_text("feature\n")
        self.cudl("commit", "-m", f"the feature's {name}", cwd=f)
        (self.w / f"notes/{name}.md").write_text("main\n")
        self.cudl("commit", "-m", f"main's {name}")

    def test_a_lab_conflict_in_sync_leaves_mains_pin(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.conflict(f1)
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertIn("lab merge conflicts in: notes/x.md", p.stderr)
        self.assertEqual(self.head(f1 / "code/beta"), new)  # the checkout follows the merge before it stops
        (f1 / "notes/x.md").write_text("both\n")
        self.cudl("commit", "-m", "main merged", cwd=f1)
        self.assertEqual(self.pin(f1, "code/beta"), new)
        self.cudl("finish", "f1")
        self.assertEqual(self.pin(self.w, "code/beta"), new)

    def test_commit_after_a_merge_by_hand_leaves_mains_pin(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        old = self.pin(f1, "code/beta")
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        self.git(f1, "merge", "-q", "--no-edit", "main")  # plain git leaves code/beta's checkout behind
        self.assertEqual(self.head(f1 / "code/beta"), old)
        (f1 / "notes/y.md").write_text("y\n")
        out = self.cudl("commit", "-m", "y", cwd=f1).stdout
        self.assertIn("beta: pinned at", out)
        self.assertEqual(self.pin(f1, "code/beta"), new)
        self.assertEqual(self.head(f1 / "code/beta"), new)

    def test_commit_of_a_stopped_merge_by_hand_leaves_mains_pin(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.conflict(f1)
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        self.assertNotEqual(self.sh("git", "merge", "-q", "--no-edit", "main", cwd=f1, check=False).returncode, 0)
        (f1 / "notes/x.md").write_text("both\n")
        p = self.cudl("commit", "--lab", "notes/x.md", "-m", "merged", cwd=f1, check=False)  # a partial commit
        self.assertIn("in the middle of a merge", p.stderr)
        self.assertNotEqual(self.head(f1 / "code/beta"), new)  # refused before it changed anything
        self.cudl("commit", "-m", "main merged", cwd=f1)
        self.assertEqual(self.pin(f1, "code/beta"), new)
        self.assertEqual(self.head(f1 / "code/beta"), new)

    def test_commit_moves_a_left_behind_checkout_with_an_untracked_file(self):
        """The code review: a checkout with a build output in it was skipped, and its old pin recorded."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        self.git(f1, "merge", "-q", "--no-edit", "main")
        (f1 / "code/beta/build.out").write_text("x\n")
        (f1 / "notes/y.md").write_text("y\n")
        self.cudl("commit", "-m", "y", cwd=f1)
        self.assertEqual(self.pin(f1, "code/beta"), new)
        self.assertEqual(self.head(f1 / "code/beta"), new)
        self.assertTrue((f1 / "code/beta/build.out").exists())

    def test_commit_says_why_it_leaves_a_checkout_with_changes_behind(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        old = self.pin(f1, "code/beta")
        self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        self.git(f1, "merge", "-q", "--no-edit", "main")
        (f1 / "code/beta/README").write_text("edited\n")  # a tracked file: a checkout would carry or refuse it
        (f1 / "notes/y.md").write_text("y\n")
        out = self.cudl("commit", "-m", "y", cwd=f1).stdout
        self.assertIn(f"beta: left at {old[:10]}", out)
        self.assertEqual(self.head(f1 / "code/beta"), old)

    def test_commit_keeps_a_new_commit_on_a_pinned_checkout_over_a_stale_pin(self):
        """The code review: it said it was taking main's pin, then recorded the new commit (rightly)."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.stale_pin(f1)
        self.work(self.w, "beta", "b2", "2\n", "main moves beta again")
        u = f1 / "code/beta"
        (u / "u").write_text("u\n")
        self.git(u, "add", "u")
        self.git(u, "commit", "-q", "-m", "U")
        self.assertNotEqual(self.sh("git", "merge", "-q", "--no-edit", "main", cwd=f1, check=False).returncode, 0)
        out = self.cudl("commit", "-m", "merged", cwd=f1).stdout
        self.assertNotIn("taking", out)
        self.assertEqual(self.pin(f1, "code/beta"), self.head(u))

    def test_commit_refuses_a_merge_with_unresolved_files(self):
        """The code review: `cudl commit` concludes a stopped sync, and committed the conflict markers."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.conflict(f1)
        self.cudl("sync", cwd=f1, check=False)
        p = self.cudl("commit", "-m", "merged", cwd=f1, check=False)
        self.assertIn("unresolved conflicts", p.stderr)
        self.assertIn("notes/x.md", p.stderr)
        self.assertTrue(self.sh("git", "rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=f1, check=False).stdout)

    def test_commit_concludes_a_merge_that_changes_nothing(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.conflict(f1)
        self.assertNotEqual(self.sh("git", "merge", "-q", "--no-edit", "main", cwd=f1, check=False).returncode, 0)
        self.git(f1, "checkout", "--ours", "notes/x.md")
        self.cudl("commit", "-m", "kept ours", cwd=f1)
        self.assertFalse(self.sh("git", "rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=f1, check=False).stdout)
        self.assertEqual(self.git(f1, "log", "-1", "--format=%s"), "kept ours")

    def test_sync_puts_back_a_pin_main_had_before(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        _, new = self.stale_pin(f1)
        self.assertIn("an older pin of main's", self.cudl("sync", cwd=f1).stdout)  # nothing to merge
        self.assertEqual(self.pin(f1, "code/beta"), new)
        self.assertEqual(self.head(f1 / "code/beta"), new)

    def test_finish_wont_put_back_a_pin_main_had_before(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        _, new = self.stale_pin(f1)
        p = self.cudl("finish", "f1", check=False)
        self.assertIn("beta: finishing f1 would put back", p.stderr)
        self.assertIn("cudl sync -f f1", p.stderr)
        self.assertEqual(self.pin(self.w, "code/beta"), new)

    def test_finish_of_a_feature_behind_mains_pin(self):
        self.cudl("new", "f1", "-r", "alpha")
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")  # f1 still pins the older one
        self.cudl("finish", "f1")
        self.assertEqual(self.pin(self.w, "code/beta"), new)

    def test_a_gitmodules_conflict_in_sync_leaves_mains_pin(self):
        """The code review: the repos were read again from the conflicted .gitmodules, which yields none."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        for top, value in ((f1, "true"), (self.w, "false")):
            self.git(top, "config", "-f", ".gitmodules", "submodule.beta.fetchRecurseSubmodules", value)
            self.git(top, "commit", "-q", "-m", "beta's fetch setting", ".gitmodules")
        new = self.work(self.w, "beta", "b1", "1\n", "main moves beta")
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertIn(".gitmodules", p.stderr)
        self.assertEqual(self.head(f1 / "code/beta"), new)

    def test_finish_checks_the_pins_of_a_merge_it_resolves_itself(self):
        """The code review: merge-tree reports the INDEX.md conflict that finish resolves, and the check
        was skipped. (Its merge=ours driver normally prevents the conflict.)"""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        _, new = self.stale_pin(f1)
        self.git(self.w, "config", "--unset", "merge.ours.driver")
        for top, text in ((f1, "f1\n"), (self.w, "main\n")):
            (top / "journal/INDEX.md").write_text(text)
            self.git(top, "commit", "-q", "-m", "an index", "journal/INDEX.md")
        p = self.cudl("finish", "f1", check=False)
        self.assertIn("beta: finishing f1 would put back", p.stderr)
        self.assertEqual(self.pin(self.w, "code/beta"), new)

    def test_a_gitlink_conflict_takes_mains_pin_over_an_older_one(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.stale_pin(f1)
        self.conflict(f1)  # so the sync stops right after the merge
        newer = self.work(self.w, "beta", "b2", "2\n", "main moves beta again")
        self.cudl("sync", cwd=f1, check=False)  # both sides changed the gitlink
        self.assertEqual(self.git(f1, "ls-files", "-s", "code/beta").split()[1:3], [newer, "0"])
        self.assertEqual(self.head(f1 / "code/beta"), newer)


    # --- the labs' feedback, October ---

    def test_commit_leaves_out_what_isnt_a_repo_under_code(self):
        """An untracked entry under a feature's code/ (a build link, say) stays out of the lab's commit;
        sync and finish go past it, and the finish keeps it (a lab's feedback, filed twice)."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/link").symlink_to(f / "code/alpha")
        (f / "code/hidden").symlink_to(f / "code/alpha")  # and one the user had git ignore
        info = Path(self.git(f, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info"
        info.mkdir(exist_ok=True)
        (info / "exclude").write_text("/code/hidden\n")
        (f / "notes/n.md").write_text("n\n")
        out = self.cudl("commit", "-m", "notes", cwd=f).stdout
        self.assertIn("left out code/link", out)
        self.assertNotIn("code/link", self.git(f, "ls-tree", "-r", "--name-only", "HEAD"))
        self.assertIn("notes/n.md", self.git(f, "ls-tree", "-r", "--name-only", "HEAD"))
        self.cudl("sync", cwd=f)
        self.cudl("finish", "f1")
        self.assertFalse(f.exists())
        for name in ("link", "hidden"):
            kept = list((self.w / "scratch").glob(f"f1-*/code/{name}"))
            self.assertEqual(len(kept), 1)
            self.assertTrue(kept[0].is_symlink())

    def test_new_checks_signing_before_it_makes_anything(self):
        """Signing that fails (a dead agent socket) stops `new` before anything is made; it used to leave
        the worktree and both branches, so a rerun failed on them (three reports from the labs)."""
        p = self.cudl("new", "f1", "-r", "alpha", check=False, env=self.fake_signer(works=False))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("nothing was made", p.stderr)
        self.assertFalse((self.w / "wt/f1").exists())
        self.assertEqual(self.git(self.w, "branch", "--list", "feat/f1"), "")
        self.assertEqual(self.git(self.w / "code/alpha", "branch", "--list", "f1"), "")
        self.cudl("new", "f1", "-r", "alpha", env=self.fake_signer())

    def test_new_doesn_t_wait_for_a_signer_that_never_answers(self):
        """An SSH agent whose connection went away can take the request and never answer: the probe
        gives up, nothing made, and leaves no signer behind (found as this was built)."""
        pidfile = self.root / "signer.pid"
        hung = self.root / "hung-signer"
        hung.write_text(f"#!/bin/sh\necho $$ > '{pidfile}'\nexec sleep 600\n")
        hung.chmod(0o755)
        env = dict(self.fake_signer(), GIT_CONFIG_VALUE_2=str(hung), CUDL_SIGNING_PROBE_TIMEOUT="2")
        self.assertEqual(env["GIT_CONFIG_KEY_2"], "gpg.ssh.program")
        p = self.cudl("new", "f1", "-r", "alpha", check=False, env=env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("doesn't answer", p.stderr)
        self.assertFalse((self.w / "wt/f1").exists())
        self.assertFalse(Path(f"/proc/{pidfile.read_text().strip()}").exists())


    def test_a_stray_clone_under_code_doesn_t_stop_a_sync_or_finish(self):
        """A clone under code/ shows as `code/x/`, with a slash: it didn't match the stray, and a sync and a
        finish asked to commit it (Codex's code review)."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        clone = f / "code/a clone"
        self.git(self.root, "clone", "-q", str(self.up_b), str(clone))
        self.cudl("commit", "-m", "nothing", cwd=f, check=False)
        self.cudl("sync", cwd=f)
        self.cudl("finish", "f1")
        self.assertTrue(any((self.w / "scratch").glob("f1-*/code/a clone/.git")))

    # --- the labs' feedback, November ---

    CLEARED = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CUDL_SESSION_ID", "CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION")

    def fake_tmux(self):
        """A tmux (and a claude) on PATH. tmux logs each call: its arguments, which of the cleared variables
        it got, and its SSH_AUTH_SOCK. Its server runs unless the file tmux-no-server exists; it has our
        session while tmux-has exists, which new-session makes unless tmux-dies exists (a command that
        ends at once); show-environment prints tmux-env. claude prints its arguments."""
        bin_dir = self.root / "bin"
        bin_dir.mkdir(exist_ok=True)
        self.tmux_log = self.root / "tmux-calls"
        (bin_dir / "tmux").write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            f"root, args = {str(self.root)!r}, sys.argv[1:]\n"
            f"with open({str(self.tmux_log)!r}, 'a') as f:\n"
            f"    f.write(json.dumps({{'args': args, 'env': [v for v in {self.CLEARED!r} if v in os.environ],\n"
            f"                        'sock': os.environ.get('SSH_AUTH_SOCK')}}) + '\\n')\n"
            f"def there(name):\n"
            f"    return os.path.exists(os.path.join(root, name))\n"
            f"if args[0] == 'list-sessions':\n"
            f"    sys.exit(1 if there('tmux-no-server') else 0)\n"
            f"if args[0] == 'show-environment' and there('tmux-env'):\n"
            f"    print(open(os.path.join(root, 'tmux-env')).read(), end='')\n"
            f"if args[0] == 'has-session':\n"
            f"    sys.exit(0 if there('tmux-has') else 1)\n"
            f"if args[0] == 'new-session' and not there('tmux-dies'):\n"
            f"    open(os.path.join(root, 'tmux-has'), 'w').close()\n")
        (bin_dir / "claude").write_text("#!/bin/sh\nprintf '[%s]\\n' \"$@\"\n")
        for f in bin_dir.iterdir():
            f.chmod(0o755)
        return {"PATH": f"{bin_dir}:{os.environ['PATH']}"}

    def tmux_calls(self):
        return [json.loads(line) for line in self.tmux_log.read_text().splitlines()]

    def new_session(self):
        """The arguments of the last new-session; and the session is gone again, for the next open."""
        (self.root / "tmux-has").unlink(missing_ok=True)
        return next(c for c in reversed(self.tmux_calls()) if c["args"][0] == "new-session")

    def test_open_starts_the_agent_in_a_tmux_session_of_its_own(self):
        """block-building-lab's feedback (11-09, 11-13): open made a tmux window and switched the user's
        terminal to it, mid-conversation when an agent opened it for them; the user wants each feature's
        session in a tmux session of its own, named <lab>-<feature> as all theirs are, left detached."""
        self.cudl("new", "f1")
        tmux, ids = self.fake_tmux(), dict.fromkeys(self.CLEARED, "parent")
        out = self.cudl("open", "f1", env={**tmux, **ids}).stdout
        calls = self.tmux_calls()
        self.assertEqual([c["args"][0] for c in calls], ["list-sessions", "has-session", "new-session", "has-session"])
        self.assertEqual(calls[1]["args"], ["has-session", "-t", "=wrap-f1"])
        new = self.new_session()["args"]
        self.assertEqual(new[:8], ["new-session", "-d", "-s", "wrap-f1", "-n", "f1", "-c", str(self.w / "wt/f1")])
        self.assertIn("tmux attach -t '=wrap-f1'", out)  # quoted: zsh would expand =wrap-f1 (Codex, Fable)
        # tmux runs without the ids too: a server it starts would hand them to every session after
        self.assertEqual([c["env"] for c in calls], [[]] * 4)
        # what runs there is what --print gives, as arguments no shell reads, and the agent gets none of
        # the variables, not even empty
        printed = self.cudl("open", "f1", "--print").stdout.strip()
        self.assertEqual(printed, f"cd {self.w / 'wt/f1'} && {shlex.join(new[8:])}")
        self.assertEqual(new[8], "env")
        self.assertEqual(self.sh(*new[8:], env={**tmux, **ids}).stdout, "[]\n")  # claude, no arguments
        self.cudl("open", "f1", "-c", "; ".join(f"echo ${{{v}+set}}-" for v in self.CLEARED), env=tmux)
        self.assertEqual(self.sh(*self.new_session()["args"][8:], env=ids).stdout, "-\n" * len(self.CLEARED))
        # inside tmux: still detached, never a window, and how to get there from inside
        out = self.cudl("open", "f1", env={**tmux, "TMUX": f"{self.root}/tmux-socket,1,0"}).stdout
        self.assertIn("tmux switch-client -t '=wrap-f1'", out)
        self.assertEqual({c["args"][0] for c in self.tmux_calls()},
                         {"list-sessions", "show-environment", "has-session", "new-session"})

    def test_open_takes_the_tmux_session_s_environment(self):
        """Fable's code review: new-session takes tmux's update-environment variables from the shell that
        runs it, an agent's, whose SSH_AUTH_SOCK can be long dead, where the window had the session's."""
        self.cudl("new", "f1")
        tmux = self.fake_tmux()
        (self.root / "tmux-env").write_text("SSH_AUTH_SOCK=/live/agent.1\n-DISPLAY\nCLAUDECODE=1\n")
        self.cudl("open", "f1", env={**tmux, "TMUX": f"{self.root}/tmux-socket,1,0", "SSH_AUTH_SOCK": "/stale/agent.0"})
        new = self.new_session()
        self.assertEqual(new["sock"], "/live/agent.1")
        self.assertEqual(new["env"], [])
        # outside tmux there is no session to take it from: the opener's
        self.cudl("open", "f1", env={**tmux, "SSH_AUTH_SOCK": "/stale/agent.0"})
        self.assertEqual(self.new_session()["sock"], "/stale/agent.0")

    def test_open_leaves_a_session_that_is_already_there(self):
        self.cudl("new", "f1")
        tmux = self.fake_tmux()
        (self.root / "tmux-has").write_text("")
        p = self.cudl("open", "f1", env=tmux, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("tmux attach -t '=wrap-f1'", p.stderr)
        self.assertIn("--print", p.stderr)  # for another session beside it, by hand
        self.assertEqual([c["args"][0] for c in self.tmux_calls()], ["list-sessions", "has-session"])

    def test_open_says_when_the_session_ended_at_once(self):
        """Fable's code review: an agent not on the tmux server's PATH, or a mistake in -c, ends the session
        at once, and open said it had opened it."""
        self.cudl("new", "f1")
        tmux = self.fake_tmux()
        (self.root / "tmux-dies").write_text("")
        p = self.cudl("open", "f1", env=tmux, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("ended at once", p.stderr)
        self.assertIn("--print", p.stderr)
        self.assertNotIn("opened", p.stdout)

    def test_open_won_t_start_a_tmux_server_from_an_agent_s_shell(self):
        """Fable's code review: a tmux server started by open from an agent's shell keeps that environment
        (GIT_EDITOR=true, Claude Code's own variables) for every tmux session after it."""
        self.cudl("new", "f1")
        tmux = self.fake_tmux()
        (self.root / "tmux-no-server").write_text("")
        p = self.cudl("open", "f1", env={**tmux, "CLAUDECODE": "1"}, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no tmux server", p.stderr)
        self.assertIn("--print", p.stderr)
        self.assertNotIn("new-session", [c["args"][0] for c in self.tmux_calls()])
        self.cudl("open", "f1", env=tmux)  # from your own shell it starts one
        self.assertEqual(self.new_session()["args"][3], "wrap-f1")

    def test_open_gives_the_agent_its_first_prompt(self):
        """block-building-lab's feedback (11-09): a first prompt needed -c with the agent's command spelled
        out. The prompt is the agent's argument after `--` (Codex: `--prompt=--help` gave the help), and no
        shell reads it (Codex, Fable: fish reads backslashes in quotes its own way)."""
        self.cudl("new", "f1")
        tmux = self.fake_tmux()
        line = self.cudl("open", "f1", "--prompt", "pick up the handoff's next step", "--print").stdout
        self.assertEqual(self.sh("sh", "-c", line, env=tmux).stdout, "[--]\n[pick up the handoff's next step]\n")
        line = self.cudl("open", "f1", "--prompt=--help", "--print").stdout
        self.assertEqual(self.sh("sh", "-c", line, env=tmux).stdout, "[--]\n[--help]\n")
        prompt = "Explain \\\\server\\share, 'quoted', $HOME and a trailing \\"
        self.cudl("open", "f1", "--prompt", prompt, env={**tmux, "SHELL": str(self.root / "no-such-shell")})
        self.assertEqual(self.sh(*self.new_session()["args"][8:], env=tmux).stdout, f"[--]\n[{prompt}]\n")
        p = self.cudl("open", "f1", "--prompt", "x", "-c", "true", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--prompt", p.stderr)

    def test_open_names_the_session_as_tmux_keeps_it(self):
        """tmux changes some characters of a session's name (`.` and `:`), and reads others (`#{…}` is a
        format): the name is made of letters, digits, `_` and `-`, so it is the one tmux has (Codex, Fable)."""
        self.cudl("new", "v1.2")
        tmux = self.fake_tmux()
        out = self.cudl("open", "v1.2", env=tmux).stdout
        self.assertEqual(self.tmux_calls()[1]["args"][2], "=wrap-v1_2")
        self.assertIn("'=wrap-v1_2'", out)
        odd = self.root / "odd #{x} lab"
        self.cudl("init", str(odd), cwd=self.root)
        self.cudl("new", "f1", cwd=odd)
        self.new_session()
        self.cudl("open", "f1", cwd=odd, env=tmux)
        self.assertEqual(self.new_session()["args"][3], "odd___x__lab-f1")

    def test_open_without_tmux_says_to_print_the_command(self):
        self.cudl("new", "f1")
        bare = self.root / "no-tmux"
        bare.mkdir()
        for tool in ("git", "python3"):
            (bare / tool).symlink_to(shutil.which(tool))
        p = self.cudl("open", "f1", check=False, env={"PATH": str(bare)})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--print", p.stderr)

    def test_sync_says_why_a_lab_merge_didn_t_start(self):
        """segmentation-lab's feedback (10-29): main added a repo where the feature's worktree had an
        untracked file (a stray under code/ doesn't stop a sync); git wouldn't start the merge, and sync
        went on to commit it: 'nothing added to commit', without git's reason, rerun after rerun."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        (f1 / "code/gamma").symlink_to(f1 / "code/alpha")  # kept there for tests
        self.cudl("add", "gamma", str(self.upstream("gamma", "main")))
        old_beta = self.pin(f1, "code/beta")
        (self.w / "code/beta/b").write_text("b\n")  # and main moves the pin of a repo f1 doesn't own
        self.cudl("commit", "-A", "-m", "beta moves")
        before = self.head(f1)
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("untracked file", p.stderr)  # found by the rehearsal now, before git's merge would say it
        self.assertIn("code/gamma", p.stderr)
        self.assertNotIn("nothing added to commit", p.stderr)
        self.assertEqual(self.head(f1), before)
        self.assertNotEqual(self.sh("git", "rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=f1, check=False).returncode, 0)
        # nothing of the merge moved: not beta's checkout, nor its pin in the index
        self.assertEqual(self.head(f1 / "code/beta"), old_beta)
        self.assertIn(old_beta, self.git(f1, "ls-files", "-s", "code/beta"))
        (f1 / "code/gamma").unlink()
        self.cudl("sync", cwd=f1)
        self.assertEqual(self.head(f1 / "code/gamma"), self.pin(f1, "code/gamma"))
        self.assertEqual(self.head(f1 / "code/beta"), self.pin(self.w, "code/beta"))
        self.assertNotEqual(self.pin(self.w, "code/beta"), old_beta)

    # --- sync rehearses its merges; a lab-only sync ---

    def test_sync_that_would_conflict_refuses_before_it_writes(self):
        """A feature owning alpha (whose base merges cleanly) and beta (whose base conflicts): sync names
        beta and the file, and writes nothing, not alpha's merge, not an ended session's log
        (segmentation-lab's report, 10-25: conflicts stopped syncs partway)."""
        self.cudl("new", "f1", "-r", "alpha", "-r", "beta")
        f1 = self.w / "wt/f1"
        self.work(f1, "beta", "b", "feature\n", "f1's b")
        for repo, branch, name, text in (("alpha", "dev", "a2", "2\n"), ("beta", "main", "b", "main\n")):
            (self.w / "code" / repo / name).write_text(text)
            self.git(self.w / "code" / repo, "add", name)
            self.git(self.w / "code" / repo, "commit", "-q", "-m", f"main's {name}")
        self.cudl("commit", "-m", "main moves")
        sid = "5a5a5a5a-0000-4000-8000-000000000001"
        self.session("session-start", sid, f1)
        log = next((f1 / "journal/sessions").glob(f"*-{sid[:8]}.md"))
        log.write_text("".join(l for l in log.read_text().splitlines(keepends=True) if not l.startswith("running_since:"))
                       .replace("\nstarted:", "\nended: 2026-11-15T00:00:00+01:00\nstarted:", 1))
        heads = {r: self.head(f1 / "code" / r) for r in ("alpha", "beta")}
        lab = self.head(f1)
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("beta", p.stderr)
        self.assertIn("conflict", p.stderr)
        self.assertNotIn("alpha:", p.stderr)
        self.assertEqual({r: self.head(f1 / "code" / r) for r in ("alpha", "beta")}, heads)
        self.assertEqual(self.head(f1), lab)
        self.assertIn(log.name, self.git(f1, "status", "--porcelain"))

    def test_a_lab_conflict_stops_in_the_lab_merge_after_the_code_merges(self):
        """A lab file changed on both sides isn't refused up front: the lab merge is the last, so it stops
        in it, pins and index resolved, as it always did, and `cudl commit` concludes it (Fable's code
        review: the up-front refusal's hand merge was the worse path). journal.md changed on both sides,
        in a lab without the template's attribute, isn't among its conflicts."""
        attrs = self.w / ".gitattributes"
        attrs.write_text("".join(l for l in attrs.read_text().splitlines(True) if not l.startswith("journal.md ")))
        self.cudl("commit", "--lab", ".gitattributes", "-m", "an older lab's attributes")
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        for top, text in ((f1, "feature\n"), (self.w, "main\n")):
            (top / "notes/x.md").write_text(text)
            with open(top / "journal.md", "a") as f:
                f.write(f"- {text}")
            self.cudl("commit", "-m", "x", cwd=top)
        (self.w / "code/alpha/a2").write_text("2\n")
        self.git(self.w / "code/alpha", "add", "a2")
        self.git(self.w / "code/alpha", "commit", "-q", "-m", "main's a2")
        self.cudl("commit", "-m", "main moves")
        head = self.head(f1 / "code/alpha")
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("lab merge conflicts in: notes/x.md", p.stderr)
        self.assertNotEqual(self.head(f1 / "code/alpha"), head)  # the code merge before it went through
        (f1 / "notes/x.md").write_text("both\n")
        self.cudl("commit", "-m", "merged main", cwd=f1)
        journal = (f1 / "journal.md").read_text()
        self.assertIn("- feature", journal)
        self.assertIn("- main", journal)
        self.assertTrue(self.clean(f1))

    def test_sync_refuses_an_untracked_file_in_the_way_before_the_code_merges(self):
        """A stray where main adds a repo (the clean check lets strays under code/ through): refused before
        alpha's clean merge, not after it (Codex's plan review)."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        (f1 / "code/gamma").symlink_to(f1 / "code/alpha")
        (self.w / "code/alpha/a2").write_text("2\n")
        self.git(self.w / "code/alpha", "add", "a2")
        self.git(self.w / "code/alpha", "commit", "-q", "-m", "main's a2")
        self.cudl("commit", "-m", "main moves")
        self.cudl("add", "gamma", str(self.upstream("gamma", "main")))
        head = self.head(f1 / "code/alpha")
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("code/gamma", p.stderr)
        self.assertEqual(self.head(f1 / "code/alpha"), head)

    def test_a_lab_only_sync_leaves_the_code_alone(self):
        """`sync --lab-only` takes main's lab (an upgrade, a note) and leaves the code branches the feature
        owns where they are, conflicting base and all, and says so; with --rebase it is refused."""
        self.cudl("new", "f1", "-r", "beta")
        f1 = self.w / "wt/f1"
        self.work(f1, "beta", "b", "feature\n", "f1's b")
        (self.w / "code/beta/b").write_text("main\n")
        self.git(self.w / "code/beta", "add", "b")
        self.git(self.w / "code/beta", "commit", "-q", "-m", "main's b")
        (self.w / "notes/n.md").write_text("from main\n")
        self.cudl("commit", "-m", "main moves")
        head = self.head(f1 / "code/beta")
        out = self.cudl("sync", "--lab-only", cwd=f1).stdout
        self.assertTrue((f1 / "notes/n.md").is_file())
        self.assertEqual(self.head(f1 / "code/beta"), head)
        self.assertEqual(self.pin(f1, "code/beta"), head)
        self.assertIn("beta", out)
        self.assertIn("not merged", out)
        self.assertTrue(self.clean(f1))
        p = self.cudl("sync", "--lab-only", "--rebase", cwd=f1, check=False)
        self.assertNotEqual(p.returncode, 0)

    def test_an_upgrade_that_replaces_a_tracked_directory_isn_t_in_the_way(self):
        """An older lab's tracked `.claude/skills/wrap/` becomes a link at an upgrade: the rehearsal counted
        the directory as an untracked file in the way (Codex's code review); only untracked files count."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        d = self.w / "tools/old"
        d.mkdir(parents=True)
        (d / "x").write_text("x\n")
        self.cudl("commit", "-m", "a tracked directory", cwd=self.w)
        self.cudl("sync", cwd=f1)
        self.git(self.w, "rm", "-q", "-r", "tools/old")
        (self.w / "tools").mkdir(exist_ok=True)
        (self.w / "tools/old").symlink_to("../notes")
        self.cudl("commit", "-m", "the directory becomes a link")
        self.cudl("sync", cwd=f1)
        self.assertTrue((f1 / "tools/old").is_symlink())

    def test_a_lab_only_sync_after_the_parent_finished(self):
        """A lab-only sync of a child whose parent is finished leaves the parent records for the full sync,
        and names the base the full sync merges (where the parent went, not the parent: the code review)."""
        self.stack("p", "c")
        ct = self.w / "wt/c"
        self.cudl("finish", "p")
        (self.w / "code/alpha/m").write_text("m\n")
        self.git(self.w / "code/alpha", "add", "m")
        self.git(self.w / "code/alpha", "commit", "-q", "-m", "main moves on")
        self.cudl("commit", "-m", "main moves")
        out = self.cudl("sync", "--lab-only", cwd=ct).stdout
        self.assertIn("alpha's base dev not merged", out)
        self.assertEqual(self.git(self.w, "config", "branch.feat/c.cudlparent"), "p")  # for the full sync
        out = self.cudl("sync", cwd=ct).stdout
        self.assertIn("p is finished", out)
        self.assertEqual(self.sh("git", "config", "branch.feat/c.cudlparent", cwd=self.w, check=False).stdout, "")

    def test_a_lab_only_sync_leaves_owned_code_in_flight_alone(self):
        """An owned repo with uncommitted work, or a merge stopped in it: nothing in a lab-only sync reads or
        moves it, so it doesn't refuse (Fable's code review)."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        (f1 / "code/alpha/wip").write_text("in flight\n")
        (self.w / "notes/n.md").write_text("from main\n")
        self.cudl("commit", "-m", "a note")
        self.cudl("sync", "--lab-only", cwd=f1)
        self.assertTrue((f1 / "notes/n.md").is_file())
        self.assertTrue((f1 / "code/alpha/wip").is_file())

    def test_sync_checks_signing_before_it_writes(self):
        """Codex's review of the plan: a merge whose commit failed on signing (a dead agent socket, often
        here) stopped sync partway, said to be a merge conflict."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        dev = self.w / "code/alpha"
        self.git(dev, "switch", "-q", "dev")
        (dev / "d").write_text("d\n")
        self.git(dev, "add", "d")
        self.git(dev, "commit", "-qm", "dev moves")
        # f1's own commit, by plain git: the merge of dev needs one, and sync records its pin first, so
        # a probe after that write would let it through (Fable's code review)
        (f1 / "code/alpha/x").write_text("x\n")
        self.git(f1 / "code/alpha", "add", "x")
        self.git(f1 / "code/alpha", "commit", "-qm", "x")
        before = (self.head(f1), self.head(f1 / "code/alpha"))
        p = self.cudl("sync", cwd=f1, check=False, env=self.fake_signer(works=False))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("nothing was synced", p.stderr)
        self.assertNotIn("merge conflict", p.stderr)
        self.assertEqual((self.head(f1), self.head(f1 / "code/alpha")), before)
        self.assertNotEqual(self.pin(f1, "code/alpha"), before[1])  # its pin not recorded either
        self.cudl("sync", cwd=f1, env=self.fake_signer())
        self.assertEqual(self.sh("git", "merge-base", "--is-ancestor", self.head(dev), "HEAD", cwd=f1 / "code/alpha",
                                 check=False).returncode, 0)

    def test_sync_checks_the_signer_of_each_repo_it_commits_in(self):
        """Codex's code review: a code repo can sign with settings of its own (on where the lab's are off,
        another key); its merge's commit failed, partway, said to be a merge conflict."""
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        dev = self.w / "code/alpha"
        self.git(dev, "switch", "-q", "dev")
        (dev / "d").write_text("d\n")
        self.git(dev, "add", "d")
        self.git(dev, "commit", "-qm", "dev moves")
        (f1 / "code/alpha/x").write_text("x\n")
        self.cudl("commit", "-A", "-m", "x", cwd=f1)
        env = self.fake_signer(works=False)  # as alpha's own config, the lab's signing off
        for i in range(int(env["GIT_CONFIG_COUNT"])):
            self.git(dev, "config", env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"])
        before = (self.head(f1), self.head(f1 / "code/alpha"))
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("nothing was synced", p.stderr)
        self.assertEqual((self.head(f1), self.head(f1 / "code/alpha")), before)
        self.assertNotEqual(self.sh("git", "rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=f1 / "code/alpha",
                                    check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
