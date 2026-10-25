"""End-to-end tests of cudl. The lab commits cudl makes for a command: journal.md at a lab merge (both
sides' entries kept), and the caller's trailers on each of them."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # helpers.py, however the tests run
from helpers import CudlTest  # noqa: E402

TRAILER = "X-Session: s1"


class TestJournalMerge(CudlTest):
    def append(self, top, line, msg):
        (top / "journal.md").write_text((top / "journal.md").read_text() + f"\n## {msg}\n\n- {line}\n")
        self.cudl("commit", "--lab", "journal.md", "-m", msg, cwd=top)

    def without_the_attribute(self):
        """A lab made before the template had `journal.md merge=union`, as every lab upgraded from then is."""
        attrs = self.w / ".gitattributes"
        attrs.write_text("".join(l for l in attrs.read_text().splitlines(True) if not l.startswith("journal.md ")))
        self.cudl("commit", "--lab", ".gitattributes", "-m", "an older lab's attributes")

    def test_sync_keeps_both_sides_journal_entries(self):
        """block-building-lab's feedback: a sync stopped whenever the feature and main had both appended."""
        self.without_the_attribute()
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.append(f1, "f1's finding", "f1")
        self.append(self.w, "main's finding", "main")
        out = self.cudl("sync", cwd=f1).stdout
        text = (f1 / "journal.md").read_text()
        self.assertIn("f1's finding", text)
        self.assertIn("main's finding", text)
        self.assertNotIn("<<<<<<<", text)
        self.assertIn("journal.md: both sides' entries kept", out)
        self.assertTrue(self.clean(f1))

    def test_a_deleted_journal_still_stops_a_sync(self):
        self.without_the_attribute()
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.git(f1, "rm", "-q", "journal.md")
        self.git(f1, "commit", "-q", "-m", "no journal")
        self.append(self.w, "main's finding", "main")
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertIn("lab merge conflicts in: journal.md", p.stderr)

    def test_finish_keeps_both_sides_journal_entries(self):
        """main appended after the feature's last sync: finish asked for a sync first."""
        self.without_the_attribute()
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.append(f1, "f1's finding", "f1")
        self.append(self.w, "main's finding", "main")
        self.cudl("finish", "f1")
        text = (self.w / "journal.md").read_text()
        self.assertIn("f1's finding", text)
        self.assertIn("main's finding", text)
        self.assertNotIn("<<<<<<<", text)
        self.assertTrue(self.clean(self.w))

    def test_a_finish_rerun_takes_the_journal_a_run_before_merged(self):
        """Codex's plan review: a finish that stops after its lab merge (a hook, signing) goes on, when
        rerun, from the merge in progress, past the union of the run before."""
        self.without_the_attribute()
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.append(f1, "f1's finding", "f1")
        self.append(self.w, "main's finding", "main")
        self.stop_commits()
        p = self.cudl("finish", "f1", check=False)
        self.assertNotEqual(p.returncode, 0)
        (self.root / "stop").unlink()
        self.cudl("finish", "f1")
        text = (self.w / "journal.md").read_text()
        self.assertIn("f1's finding", text)
        self.assertIn("main's finding", text)

    def test_a_finish_rerun_refuses_a_journal_staged_meanwhile(self):
        """The code review (Codex, Fable): the rerun let any staged journal.md through, one that dropped
        the feature's entries too."""
        self.without_the_attribute()
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.append(f1, "f1's finding", "f1")
        self.append(self.w, "main's finding", "main")
        self.stop_commits()
        self.assertNotEqual(self.cudl("finish", "f1", check=False).returncode, 0)
        (self.root / "stop").unlink()
        self.git(self.w, "checkout", "HEAD", "--", "journal.md")  # main's alone, staged
        p = self.cudl("finish", "f1", check=False)
        self.assertIn("aren't part of this finish: journal.md", p.stderr)
        self.assertTrue((self.w / "wt/f1").is_dir())

    def stop_commits(self):
        """A pre-commit hook in the lab that fails while the file `stop` exists."""
        stop = self.root / "stop"
        stop.write_text("")
        hook = self.w / ".git/hooks/pre-commit"
        hook.write_text(f"#!/bin/sh\n[ -e '{stop}' ] && exit 1\nexit 0\n")
        hook.chmod(0o755)

    def test_the_journal_is_merged_when_another_file_stops_the_sync(self):
        self.without_the_attribute()
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        for top, text in ((f1, "f1\n"), (self.w, "main\n")):
            (top / "notes/x.md").write_text(text)
            self.cudl("commit", "--lab", "notes/x.md", "-m", "x", cwd=top)
            self.append(top, f"{text.strip()}'s finding", text.strip())
        p = self.cudl("sync", cwd=f1, check=False)
        self.assertIn("lab merge conflicts in: notes/x.md", p.stderr)
        self.assertNotIn("<<<<<<<", (f1 / "journal.md").read_text())
        self.assertNotIn("journal.md", self.git(f1, "diff", "--name-only", "--diff-filter=U"))

    def test_a_new_labs_merge_by_hand_keeps_both(self):
        self.assertIn("journal.md merge=union", (self.w / ".gitattributes").read_text().splitlines())
        self.git(self.w, "switch", "-q", "-c", "side")
        self.append(self.w, "side's finding", "side")
        self.git(self.w, "switch", "-q", "main")
        self.append(self.w, "main's finding", "main")
        self.git(self.w, "merge", "-q", "--no-edit", "side")
        text = (self.w / "journal.md").read_text()
        self.assertIn("side's finding", text)
        self.assertIn("main's finding", text)


class TestTrailers(CudlTest):
    def body(self, top, ref="HEAD"):
        return self.git(top, "log", "-1", "--format=%B", ref)

    def test_commit_s_memory_commit_takes_the_lab_message_s_trailers(self):
        """block-building-lab's feedback: from a feature, the memory commit on main lacked the trailer the
        caller had put in the lab's message."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (self.w / "memory/lesson.md").write_text("---\nname: lesson\n---\nx\n")
        (f / "code/alpha/README").write_text("changed\n")
        self.cudl("commit", "-a", "-m", "alpha: change", "-m", f"lab=notes: why\n\n{TRAILER}", cwd=f)
        self.assertEqual(self.git(self.w, "log", "-1", "--format=%s"), "memory: from f1")
        self.assertIn(TRAILER, self.body(self.w))
        self.assertEqual(self.body(f).count(TRAILER), 1)
        self.assertNotIn("X-Session", self.body(f / "code/alpha"))

    def test_commit_trailer_goes_on_the_lab_commit_once_and_not_on_code(self):
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (f / "code/alpha/README").write_text("changed\n")
        self.cudl("commit", "-a", "-m", "alpha: change", "-m", f"lab=notes\n\n{TRAILER}",
                  "--trailer", TRAILER, "--trailer", "Y-Other: 2", cwd=f)
        body = self.body(f)
        self.assertEqual(body.count(TRAILER), 1)
        self.assertIn("Y-Other: 2", body)
        self.assertIn("Code: alpha f1", body)
        code = self.body(f / "code/alpha")
        self.assertNotIn("X-Session", code)
        self.assertNotIn("Y-Other", code)

    def test_sync_trailer_goes_on_each_lab_commit_it_makes(self):
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        (f1 / "notes/n.md").write_text("n\n")
        self.cudl("commit", "-m", "notes", cwd=f1)
        (f1 / "code/alpha/f").write_text("f1\n")
        self.git(f1 / "code/alpha", "add", "f")
        self.git(f1 / "code/alpha", "commit", "-q", "-m", "f1's own")  # the pin lags: sync records it
        self.work(self.w, "alpha", "m", "main\n", "main moves alpha")
        old = self.head(f1)
        self.cudl("sync", "--trailer", TRAILER, cwd=f1)
        made = self.git(f1, "rev-list", "--first-parent", f"{old}..HEAD").split()
        self.assertGreaterEqual(len(made), 2)  # the pins, the lab merge
        for sha in made:
            self.assertIn(TRAILER, self.body(f1, sha), self.git(f1, "log", "-1", "--format=%s", sha))
        code = self.body(f1 / "code/alpha")
        self.assertTrue(code.startswith("Merge branch 'dev' into f1"))
        self.assertNotIn("X-Session", code)

    def test_finish_trailer_goes_on_its_lab_commits_not_on_code(self):
        (self.w / "memory/m.md").write_text("one\n")
        self.cudl("commit", "--lab", "memory", "-m", "memory")
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        self.work(f1, "alpha", "f", "f1\n", "f1's change")
        (self.w / "memory/m.md").write_text("two\n")  # tracked: finish commits it first, a checkpoint
        old = self.head(self.w)
        self.cudl("finish", "f1", "--no-ff", "--trailer", TRAILER)
        made = self.git(self.w, "rev-list", "--first-parent", f"{old}..HEAD").split()
        subjects = [self.git(self.w, "log", "-1", "--format=%s", sha) for sha in made]
        self.assertIn("cudl: finish f1", subjects)
        self.assertGreaterEqual(len(made), 2, subjects)
        for sha in made:
            self.assertIn(TRAILER, self.body(self.w, sha))
        self.assertIn("Cudl-op:", self.body(self.w))
        self.assertNotIn("X-Session", self.body(self.w / "code/alpha"))

    def test_a_sync_merge_that_stopped_on_the_journal_ends_with_the_trailer(self):
        """Codex's plan review: the commit that concludes a resolved merge kept git's `# Conflicts:` list."""
        attrs = self.w / ".gitattributes"
        attrs.write_text("journal/INDEX.md merge=ours\n")
        self.cudl("commit", "--lab", ".gitattributes", "-m", "an older lab's attributes")
        self.cudl("new", "f1", "-r", "alpha")
        f1 = self.w / "wt/f1"
        for top in (f1, self.w):
            (top / "journal.md").write_text((top / "journal.md").read_text() + f"\n- {top.name}\n")
            self.cudl("commit", "--lab", "journal.md", "-m", "journal", cwd=top)
        self.cudl("sync", "--trailer", TRAILER, cwd=f1)
        body = self.body(f1)
        self.assertTrue(body.startswith("Merge branch 'main' into feat/f1"), body)
        self.assertTrue(body.endswith(TRAILER), body)
        self.assertEqual(body.count(TRAILER), 1)

    def test_squash_s_lab_commit_takes_the_shared_message_s_trailers(self):
        """Codex's plan review: squash gives the lab a message of its own, without the shared one's trailers."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        for i in range(2):
            self.work(f, "alpha", f"x{i}", f"{i}\n", f"step {i}")
        self.cudl("squash", "-m", f"alpha: both steps\n\n{TRAILER}", cwd=f)
        self.assertTrue(self.body(f).startswith("cudl: squash alpha in f1"))
        self.assertIn(TRAILER, self.body(f))

    def test_a_divider_in_the_lab_message_doesn_t_hide_its_trailers(self):
        """Codex's plan review: a Markdown `---` in a body is git's divider unless --no-divider."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (self.w / "memory/lesson.md").write_text("---\nname: lesson\n---\nx\n")
        (f / "notes/n.md").write_text("n\n")
        self.cudl("commit", "-m", f"notes\n\n---\n\nmore\n\n{TRAILER}", cwd=f)
        self.assertEqual(self.git(self.w, "log", "-1", "--format=%s"), "memory: from f1")
        self.assertTrue(self.body(self.w).endswith(TRAILER))

    def test_a_lab_s_trailer_config_doesn_t_double_the_message_s_trailer(self):
        """Codex's code review: trailer.<token>.ifexists overrode -c trailer.ifexists."""
        self.git(self.w, "config", "trailer.X-Session.ifexists", "add")
        (self.w / "notes/n.md").write_text("n\n")
        self.cudl("commit", "-m", f"notes\n\n{TRAILER}", "--trailer", TRAILER)
        self.assertEqual(self.body(self.w).count(TRAILER), 1)

    def test_a_prose_ending_of_the_lab_message_isn_t_taken_for_trailers(self):
        """Fable's code review: `Next: …` as a last paragraph went onto the memory commit."""
        self.cudl("new", "f1", "-r", "alpha")
        f = self.w / "wt/f1"
        (self.w / "memory/lesson.md").write_text("---\nname: lesson\n---\nx\n")
        (f / "notes/n.md").write_text("n\n")
        self.cudl("commit", "-m", f"handoff\n\nNext: run the tests\n{TRAILER}", cwd=f)
        self.assertEqual(self.body(self.w), f"memory: from f1\n\n{TRAILER}")

    def test_a_stack_finish_from_inside_its_bottom_feature(self):
        """Fable's code review: the trailers' git ran in the process's directory, the removed worktree."""
        self.cudl("new", "f1", "-r", "alpha")
        self.work(self.w / "wt/f1", "alpha", "a", "1\n", "f1's change")
        self.cudl("new", "f2", "--from", "f1")
        self.work(self.w / "wt/f2", "alpha", "b", "2\n", "f2's change")
        self.cudl("finish", "--stack", "f2", "--trailer", TRAILER, cwd=self.w / "wt/f1")
        self.assertEqual(self.git(self.w, "log", "-1", "--format=%s"), "cudl: finish f2")
        self.assertIn(TRAILER, self.body(self.w))

    def test_a_stopped_finish_says_to_rerun_it_with_its_trailers(self):
        """Fable's code review: the rerun it named had lost them."""
        self.cudl("new", "f1", "-r", "alpha")
        self.work(self.w / "wt/f1", "alpha", "a", "1\n", "f1's change")
        self.cudl("new", "f2", "--from", "f1")
        TestJournalMerge.stop_commits(self)
        p = self.cudl("finish", "--stack", "f2", "--trailer", TRAILER, check=False)
        self.assertIn(f"rerun `cudl finish --stack f2 --trailer '{TRAILER}'`", p.stderr)

    def test_add_new_status_and_feedback_take_the_trailer(self):
        self.cudl("add", "gamma", str(self.upstream("gamma", "main")), "--trailer", TRAILER)
        self.assertIn(TRAILER, self.body(self.w))
        self.cudl("new", "f1", "-r", "alpha", "--trailer", TRAILER)
        self.assertIn(TRAILER, self.body(self.w, "feat/f1"))
        self.cudl("status", "set", "Next", "one", "--trailer", TRAILER)
        self.assertIn(TRAILER, self.body(self.w))
        self.cudl("status", "clear", "--trailer", TRAILER)
        self.assertTrue(self.body(self.w).startswith("status: main"))
        self.assertIn(TRAILER, self.body(self.w))
        self.cudl("feedback", "a note", "--trailer", TRAILER)
        self.assertIn(TRAILER, self.body(self.w))


if __name__ == "__main__":
    unittest.main()
