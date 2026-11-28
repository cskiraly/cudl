# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Csaba Kiraly
"""Working in a feature: new, take, commit, squash, sync, open, push, the WorktreeCreate hook."""

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from cudl.core import (
    AGENTS, CudlError, GIT, busy, changed_paths, check_signing, code_strays, commit_selected, common_dir,
    conflicted, git, git_ok,
    git_retry, has_staged, head_branch, head_sha, history_pins, in_progress, index_pins, is_ancestor,
    is_checkout, lab_changes, lab_lock, pinned, pinned_head, porcelain, run, short, stale_pin, status_entries,
    take_trailers, trailed,
)
from cudl.lab import (
    KEEP, Lab, base_of, base_problem, keep_since, lab_tops, require_feature, setup_local,
    validate_name,
)
from cudl.journal import (
    build_commit_index, build_index, commit_leftover_logs, log_leftovers, readable_frontmatter,
    session_file, update_frontmatter,
)
from cudl.stack import (
    private_in,
    adopt_legacy, feature_live, finish_destinations, follow_base, forget_rebase, lab_cfg,
    lab_children, lab_parent, net_result, parent_end, published_commits, rebase_checks,
    rebase_stacked, rebase_verdict, remade_commits, remake_lab, remake_plan, remake_published, rewrite_advice,
    stacked_repos,
)
from cudl.sessions import (
    PARENT_ENV, SESSION_ID_RE, commit_memory, current_session, hook_input, hook_target, link_session,
    descendants, memory_left, pins_to_record, say_left, session_tree,
)


def seed_handoff(lab, src_text, src_name, feat, goal):
    sid = current_session(lab)
    who = f", by session {sid}" if sid and any(session_file(t, sid) for t in lab_tops(lab)) else ""
    today = datetime.date.today().isoformat()
    return (f"# {feat}\n\nGoal: {goal or '(set me)'}\n\nState: just started, from {src_name}.\n\n"
            f"## Seeded from {src_name} ({today}{who})\n\n{src_text.strip()}\n")


def cmd_new(a, quiet=False):
    w = Lab.find()
    feat = a.feature
    validate_name(feat)
    main = w.main
    top = main / "wt" / feat
    repos = Lab(main).repos()
    parent = getattr(a, "from_", None)
    ptop = main / "wt" / parent if parent else None
    parent_owned = []
    if parent:
        if not feature_live(w, parent):
            raise CudlError(f"--from {parent}: no live feature {parent}")
        dirty_code = [r.name for r in repos.values() if is_checkout(ptop / r.path) and porcelain(ptop / r.path)]
        if lab_changes(ptop) or dirty_code:
            print(f"note: {parent} has uncommitted changes" + (f" (code: {', '.join(dirty_code)})" if dirty_code else "")
                  + f"; {feat} starts from its last commits (commit them in {parent}, then "
                  f"`cudl sync -f {feat}` to bring them in)", file=sys.stderr)
        parent_owned = [r.name for r in repos.values() if head_branch(ptop / r.path) == parent]
    # repos main added after the parent was made: its lab doesn't have them yet, so neither does this one
    later = [r.name for r in repos.values() if parent and not pinned(main, r.path, f"refs/heads/feat/{parent}")]
    sel = [x for item in (a.repo or []) for x in item.split(",") if x]
    if a.all:
        sel = [n for n in repos if n not in later]
    elif parent and not sel:
        sel = list(parent_owned)
    for name in sel:
        if name not in repos:
            raise CudlError(f"unknown repo {name}; known: {', '.join(repos) or 'none'}")
        if name in later:
            raise CudlError(f"{name} isn't in {parent}'s lab yet (main added it later): `cudl sync -f {parent}` "
                            f"brings it in, then make {feat}; or make {feat} without it and take it after both syncs")
    bases = {}
    for spec in a.base or []:
        name, _, branch = spec.partition("=")
        if name not in sel or not branch:
            raise CudlError(f"--base {spec}: use <repo>=<branch> for a repo in the feature")
        bases[name] = branch
    if top.exists():
        raise CudlError(f"{top} already exists")
    if git_ok(main, "rev-parse", "-q", "--verify", f"refs/heads/feat/{feat}"):
        raise CudlError(f"lab branch feat/{feat} already exists")
    for r in repos.values():
        src = main / r.path
        if not is_checkout(src):
            raise CudlError(f"{r.path} is not checked out in the main lab: git submodule update --init")
        if r.name in sel and git_ok(src, "rev-parse", "-q", "--verify", f"refs/heads/{feat}"):
            raise CudlError(f"branch {feat} already exists in {r.name}")
    for name, base in bases.items():
        why = base_problem(main / repos[name].path, repos[name], base)
        if why:
            raise CudlError(f"--base {name}={base}: {why}")
    handoff_from = getattr(a, "handoff_from", None)
    handoff_file = Path(handoff_from).resolve() if handoff_from and Path(handoff_from).is_file() else None
    if handoff_file and not handoff_file.is_relative_to(main.resolve()):  # where a link points counts
        raise CudlError(f"--handoff-from {handoff_from}: that file is outside the lab; copy it in first")
    seed, seeded = handoff_from or parent, None  # what the handoff starts from, read before any write
    if handoff_file:
        seeded = handoff_file.read_text(), handoff_from
    elif seed:  # the committed handoff, like the rest of what the new feature starts from
        ref = "HEAD" if seed == "main" else f"feat/{seed}"
        got = run(GIT + ["show", f"{ref}:handoff/{seed}.md"], main, check=False)
        if got.returncode != 0:
            raise CudlError(f"--handoff-from {seed}: no such file, and no feature with a committed "
                            f"handoff/{seed}.md" if handoff_from else f"--from {seed}: no committed handoff/{seed}.md")
        seeded = got.stdout, f"handoff/{seed}.md"
    check_signing(main, "nothing was made")  # its start commit comes after the worktrees and branches

    git(main, "worktree", "add", "-q", "-b", f"feat/{feat}", str(top), f"feat/{parent}" if parent else "HEAD")
    git(main, "config", f"branch.feat/{feat}.cudlid", os.urandom(6).hex())
    if parent:
        git(main, "config", f"branch.feat/{feat}.cudlparent", parent)
        if lab_cfg(w, parent, "cudlid"):
            git(main, "config", f"branch.feat/{feat}.cudlparentid", lab_cfg(w, parent, "cudlid"))
    for r in repos.values():
        if r.name in later:
            continue
        target = top / r.path
        if target.is_dir() and not any(target.iterdir()):
            target.rmdir()
        src = main / r.path
        if r.name in sel:
            base = bases.get(r.name) or (parent if r.name in parent_owned else r.branch)
            git(src, "worktree", "add", "-q", "-b", feat, str(target), base)
            git(src, "config", f"branch.{feat}.cudlbase", base)
            if base == parent:
                git(src, "config", f"branch.{feat}.cudlparenttip", git(src, "rev-parse", parent))
        else:
            check_out_pinned(w, top, r)
    fw = Lab(top)
    setup_local(fw)
    handoff = top / "handoff" / f"{feat}.md"
    if not handoff.exists():
        handoff.parent.mkdir(exist_ok=True)
        if seeded:
            handoff.write_text(seed_handoff(w, *seeded, feat, a.goal))
        else:
            handoff.write_text(f"# {feat}\n\nGoal: {a.goal or '(set me)'}\n\nState: just started.\n")
    old = pinned_head(top)
    git(top, "add", "-A")
    if has_staged(top):
        start = f"cudl: start feature {feat}" + (f" from {parent}" if parent else "")
        try:
            git(top, "commit", "-q", "-m", trailed(start))
        except CudlError as e:
            raise CudlError(f"{e}\n{feat} is made, all but its start commit: once commits work, "
                            f"`cudl commit -f {feat} -m \"{start}\"` completes it") from None
    keep_since(fw, old)
    link_session(fw, quiet=True)
    if not quiet:
        owned = ", ".join(sel) or "none (all repos pinned; `cudl take <repo>` to work on one)"
        print(f"feature {feat} at {top}" + (f", stacked on {parent}" if parent else "")
              + f"\n  branches: feat/{feat} in the lab, {feat} in: {owned}\n  open a session: cudl open {feat}")
    if later:
        print(f"note: {', '.join(later)} isn't in {parent}'s lab yet (main added it later); it comes in when "
              f"{parent} syncs with main (cudl sync -f {parent}) and then {feat} does", file=sys.stderr)
    return top


def check_out_pinned(w, top, r):
    """r's worktree in the feature lab at top, detached at the commit that lab pins, as a feature has
    each repo it doesn't own. Made from main's checkout of r; returns the commit."""
    src, target = w.main / r.path, top / r.path
    if not is_checkout(src):
        raise CudlError(f"{r.path} is not checked out in the main lab: git submodule update --init")
    if target.is_dir() and not any(target.iterdir()):
        target.rmdir()
    pin = pinned(top, r.path)
    if not pin:
        raise CudlError(f"{r.path} isn't in this lab's tree")
    git(src, "worktree", "add", "-q", "--detach", str(target), pin)
    return pin


def take_repo(w, r, base=None):
    """Give a pinned repo the feature's branch, at its pinned commit."""
    d = w.top / r.path
    if head_branch(d):
        raise CudlError(f"{r.name} is already on branch {head_branch(d)}")
    if git_ok(d, "rev-parse", "-q", "--verify", f"refs/heads/{w.feature}"):
        raise CudlError(f"branch {w.feature} already exists in {r.name}")
    feat = w.feature
    parent = lab_parent(w, feat)
    state, done = parent_end(w, feat)
    head = head_sha(d)
    pin = parent_pin(w, feat, r, state, done, head)
    boundary = pin if pin and is_ancestor(d, pin, head) else None  # the parent's commit this came from
    if not base:
        dest = finish_destinations(w.main, done).get(r.name) if state == "completed" else None
        if state == "live" and head_branch(w.main / "wt" / parent / r.path) == parent:
            base = parent
        elif dest and boundary and not is_ancestor(d, boundary, f"refs/heads/{dest}"):
            base = parent  # it holds the parent's commits from before a rewrite: `sync --rebase` sorts that out
        else:
            base = dest or r.branch
    tip = None
    if base == parent:
        tip = boundary or run(GIT + ["merge-base", head, f"refs/heads/{parent}"], d, check=False).stdout.strip()
    git(d, "switch", "-q", "-c", feat)
    git(d, "config", f"branch.{feat}.cudlbase", base)
    if tip:
        git(d, "config", f"branch.{feat}.cudlparenttip", tip)
    return base


def parent_pin(w, feat, r, state, done, head):
    """The commit of r that feat took from its parent, from the lab: the newest pin of r in the
    parent's lab history up to the last parent commit feat merged in, among those `head` contains
    (feat's own pin may be a commit made on the detached checkout; a sync conflict may have kept it
    over a newer parent pin)."""
    parent = lab_parent(w, feat)
    ref = f"refs/heads/feat/{parent}" if state == "live" else f"{done}^2" if done else None
    if not ref or not git_ok(w.main, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}"):
        return None  # a finish whose lab was merged before it has no second parent
    point = run(GIT + ["merge-base", f"refs/heads/feat/{feat}", ref], w.main, check=False).stdout.strip()
    # and the old copies of parent commits it has made again since (a re-signing), which the merge base misses
    starts = [point] * bool(point) + list(remade_commits(w.main, f"refs/heads/feat/{feat}", ref))
    if not starts:
        return None
    d = w.top / r.path
    seen = set()
    for c in git(w.main, "log", "--format=%H", *starts, "--", r.path, check=False).split() + starts:
        pin = run(GIT + ["rev-parse", "-q", "--verify", f"{c}:{r.path}"], w.main, check=False).stdout.strip()
        if pin and pin not in seen:
            seen.add(pin)
            if is_ancestor(d, pin, head):
                return pin
    return None


def repo_route(w, name):
    """For a repo main has committed and this feature's lab hasn't (main added it since): the syncs that
    bring it, from the feature down its stack to the first level that has it; None if there are none."""
    r = Lab(w.main).repos().get(name)
    if not r or not pinned(w.main, r.path):  # not a staged add whose commit failed
        return None
    steps, feat, seen = [], w.feature, set()
    while feat and feat not in seen:
        seen.add(feat)
        if pinned(w.main, r.path, f"refs/heads/feat/{feat}"):
            break
        state = parent_end(w, feat)[0]
        if state == "abandoned":  # where --lab-only refuses: the way on is a decision, sync's own
            steps.append(f"cudl sync -f {feat} --reparent")
            break
        steps.append(f"cudl sync -f {feat} --lab-only")
        feat = lab_parent(w, feat) if state == "live" else None
    if not steps:
        return None
    return (f"main added it since {w.feature}'s lab last caught up: {', then '.join(steps[::-1])} "
            f"{'brings' if len(steps) == 1 else 'bring'} it here")


def cmd_take(a):
    w = Lab.find()
    require_feature(w)
    repos = w.repos()
    if a.repo not in repos:
        route = repo_route(w, a.repo)
        again = f"cudl take {a.repo} -f {w.feature}" + (f" --base {a.base}" if a.base else "")
        raise CudlError(f"unknown repo {a.repo}" + (f"; {route}, then `{again}`" if route else ""))
    r = repos[a.repo]
    if not is_checkout(w.top / r.path):  # a repo main added later, left empty by the sync of an older cudl
        check_out_pinned(w, w.top, r)  # first: git in an empty directory would find the lab around it
    if a.base:
        why = base_problem(w.top / r.path, r, a.base)
        if why:
            raise CudlError(f"--base {a.base}: {why}")
    link_session(w)
    base = take_repo(w, r, a.base)
    print(f"{a.repo}: on new branch {w.feature} (base {base})")


def parse_messages(msgs, repos):
    default, per = None, {}
    for m in msgs or []:
        name, sep, rest = m.partition("=")
        if sep and (name in repos or name == "lab"):
            per[name] = rest
        elif default is None:
            default = m
        else:
            default += "\n\n" + m
    return default, per


def lab_path_known(top, p, head=True):
    """A lab path or pathspec that names something: a pattern (git judges it), a file or directory, a
    path in the index, or (head) one in HEAD, as a path `git rm` took out is."""
    return (any(c in p for c in "*?[") or (Path(top) / p).exists()
            or git_ok(top, "ls-files", "--error-unmatch", "--", p)
            or (head and bool(git(top, "ls-tree", "--name-only", "HEAD", "--", p, check=False))))


def others_logs(w, sid, merging):
    """The changed session logs here that a whole `cudl commit` by session sid leaves: every other
    session's, but those of sessions that ended (`ended:`, no `running_since:`: their ends couldn't commit
    them, and in main no sync will); sid's own and its descendants' are its to commit. During a lab merge
    only the untracked ones: a log the merge brings is staged, never untracked. Without a session (yours,
    from a shell), none: you take all."""
    if not sid:
        return []
    out = []
    for x, _, p in status_entries(w.top, "journal/sessions"):
        if not p.endswith(".md") or (merging and x != "?") or not (w.top / p).is_file():
            continue
        fm = readable_frontmatter(w.top / p)
        if fm.get("session") and fm["session"] != sid and not (fm.get("ended") and not fm.get("running_since")):
            out.append((p, fm["session"]))
    if not out:
        return []
    mine = descendants(session_tree(w), sid)
    return [p for p, s in out if s not in mine]


def cmd_commit(a):
    w = Lab.find()
    repos = w.repos()
    default, per = parse_messages(a.message, repos)
    pending, unstaged = [], []
    for r in repos.values():
        d = w.top / r.path
        if not is_checkout(d):
            continue
        if a.all_files:
            has = bool(porcelain(d))
        elif a.all:
            has = bool(porcelain(d, untracked=False))
        else:
            has = has_staged(d)
        if has:
            pending.append(r)
        elif porcelain(d):
            unstaged.append(r.name)

    problems, to_take = [], []
    for r in pending:
        d = w.top / r.path
        b = head_branch(d)
        expected = w.feature or r.branch
        if not b:
            if not w.feature:
                problems.append(f"{r.name} is detached in the main lab: switch it to {r.branch} first")
            elif git_ok(d, "rev-parse", "-q", "--verify", f"refs/heads/{w.feature}"):
                problems.append(f"{r.name} is pinned here and a branch {w.feature} already exists in it")
            else:
                to_take.append(r)  # a pinned repo with work in it: give it the feature's branch
        elif b != expected and not a.any_branch:
            problems.append(f"{r.name} is on {b}, expected {expected} (--any-branch to allow)")
        what = in_progress(d)
        if what:
            problems.append(f"{r.name} has {what} in progress")
        if conflicted(d):
            problems.append(f"{r.name} has unresolved conflicts")
        if not (per.get(r.name) or default):
            problems.append(f"no message for {r.name}: -m <msg> or -m {r.name}=<msg>")
    problems += [f"--lab {p}: no such path in the lab" for p in a.lab or [] if not lab_path_known(w.top, p)]
    merging = git_ok(w.top, "rev-parse", "-q", "--verify", "MERGE_HEAD")
    if a.lab and merging:
        problems.append("the lab is in the middle of a merge: commit it whole, without --lab")
    # a file edited to resolve it is still unmerged to git until added: what counts is a marker left in it;
    # pins and the index are cudl's to resolve
    stuck = [c for c in conflicted(w.top) if c not in {r.path for r in repos.values()} | {"journal/INDEX.md"}
             and conflict_markers(w.top / c)] if merging else []
    if stuck:
        problems.append(f"the lab has unresolved conflicts: {', '.join(stuck[:5])}: resolve them first")
    if problems:
        raise CudlError("nothing committed:\n  " + "\n  ".join(problems))
    take_trailers(per.get("lab") or default)  # for the memory commit on main too
    link_session(w)
    for r in to_take:
        print(f"{r.name}: was pinned; now on branch {w.feature} (base {take_repo(w, r)})")

    done = []
    for r in pending:
        d = w.top / r.path
        if a.all_files:
            git(d, "add", "-A")
        elif a.all:
            git(d, "add", "-u")
        try:
            git(d, "commit", "-q", "-m", per.get(r.name) or default)
        except CudlError as e:
            raise CudlError(f"{e}\ncommitted so far: {', '.join(done) or 'none'}; fix and rerun cudl commit")
        done.append(r.name)
        print(f"{r.name}: {short(head_sha(d))} on {head_branch(d)}")

    with lab_lock(w):  # against concurrent session-end and feedback commits
        if w.feature:  # a checkout a merge left behind isn't a pin to record
            follow_pins(w, repos, "MERGE_HEAD" if merging else None, "the merged branch")
        if a.lab:  # only these paths: the index lists the logs the commit holds, not a running session's
            build_commit_index(w.top, [p for p in changed_paths(w.top, *a.lab, literal=False)
                                       if p.startswith("journal/sessions/")])
        else:
            build_index(w.top)
        old, strays = pinned_head(w.top), []
        moved = [r.path for r in repos.values() if is_checkout(w.top / r.path) and pinned(w.top, r.path) != head_sha(w.top / r.path)
                 and git_ok(w.top, "diff", "--cached", "--quiet", "--", r.path)]  # a pin staged by hand stays as staged
        only = [*a.lab, *moved, "journal/INDEX.md"] if a.lab else None  # only these lab paths, plus the pins
        if only:
            # a path `git rm` took out is in neither the index nor the tree: nothing to add, and `git
            # add` would fail on it; the pathspec commit records its deletion all the same
            there = [p for p in only if lab_path_known(w.top, p, head=False)]
            if there:
                git(w.top, "add", "--", *there)
        else:
            sid = current_session(w)
            others = others_logs(w, sid, merging)
            strays = add_all(w.top)
            # in main, what another running session wrote in the shared memory is its own to commit
            staged = [] if w.feature or merging else git(w.top, "diff", "--cached", "--name-only", "--no-renames",
                                                          "-z", "--", "memory").split("\0")
            theirs = memory_left(w, sid, [p for p in staged if p])
            if theirs:
                git(w.top, "--literal-pathspecs", "reset", "-q", "--", *theirs)  # its file stays as it is
                say_left(theirs)
            if others:
                # their logs stay as they are, staged or not; the index lists exactly the logs committed
                git(w.top, "--literal-pathspecs", "reset", "-q", "--", *others)
                build_commit_index(w.top, [p for p in git(w.top, "diff", "--cached", "--name-only", "--no-renames",
                                                          "-z", "--", "journal/sessions").split("\0") if p])
                git(w.top, "add", "--", "journal/INDEX.md")
                names = sorted({readable_frontmatter(w.top / p).get("session", "")[:8] for p in others} - {""})
                print(f"journal: left {len(others)} other sessions' log{'s' if len(others) != 1 else ''} "
                      f"(sessions {', '.join(names[:4])}{' …' if len(names) > 4 else ''}): theirs to commit, "
                      f"by their own commit or end (your commit from a shell takes all)")
        if (only and not git_ok(w.top, "diff", "--cached", "--quiet", "--", *only)) or \
                (not only and (has_staged(w.top) or merging)):
            trailers = []
            for r in repos.values():
                d = w.top / r.path
                if is_checkout(d) and pinned(w.top, r.path) != head_sha(d):
                    trailers += ["--trailer", f"Code: {r.name} {head_branch(d) or 'detached'} {short(head_sha(d))}"]
            msg = per.get("lab") or default
            if not msg:
                raise CudlError("lab has changes: pass -m <msg>")
            git(w.top, "commit", "-q", "-m", trailed(msg), *trailers, *(["--", *only] if only else []))
            keep_since(w, old)
            print(f"lab: {short(head_sha(w.top))} on {head_branch(w.top)}")
        elif not done:
            print("nothing to commit")
    if strays:
        names = list(dict.fromkeys("/".join(p.split("/")[:2]) for p in strays))  # an untracked directory, once
        print(f"note: left out {', '.join(names[:3])}{' …' if len(names) > 3 else ''}: code/ holds only the "
              f"code repos; it stays, untracked (a finish keeps it in scratch/)")
    if w.feature and not a.no_memory and commit_memory(w):
        print("memory: committed on main")
    if unstaged:
        print(f"note: unstaged changes left in {', '.join(unstaged)} (-a: tracked files, -A: everything)")


def cmd_squash(a):
    """Fold a feature's commits in each code repo it owns into one, through the normal commit path."""
    w = Lab.find()
    if not w.feature:
        raise CudlError("squash works in a feature: the integration branches are never rewritten by cudl")
    feat = w.feature
    repos = w.repos()
    default, per = parse_messages(a.message, repos)
    names = [x for item in (a.repo or []) for x in item.split(",") if x] or \
        [r.name for r in repos.values() if is_checkout(w.top / r.path) and head_branch(w.top / r.path) == feat]
    parent = lab_parent(w, feat)
    state, done = parent_end(w, feat)
    if state and state != "abandoned" and any(s.state in ("rewritten", "tangled")
                                              for s in stacked_repos(w, feat, parent, state, done)):
        raise CudlError(f"{parent} was rewritten since {feat} took it in: run `cudl sync` for the options first")
    plan, problems = [], []
    for name in names:
        if name not in repos:
            problems.append(f"unknown repo {name}")
            continue
        r = repos[name]
        d = w.top / r.path
        if head_branch(d) != feat:
            problems.append(f"{name} is not on {feat} in this feature")
            continue
        if porcelain(d) or in_progress(d) or conflicted(d):
            problems.append(f"{name} has uncommitted changes or an operation in progress")
            continue
        base = git(d, "merge-base", feat, follow_base(w, feat, r, d))
        commits = git(d, "rev-list", "--reverse", f"{base}..{feat}").split()
        if len(commits) < 2:
            continue
        published = git(d, "for-each-ref", "--format=%(refname:short)", "--contains", commits[0], "refs/remotes")
        if published and not a.force:
            problems.append(f"{name}: these commits are already on {', '.join(published.split())}; squashing "
                            f"rewrites what others may have (--force if that's intended)")
            continue
        subjects = [git(d, "log", "-1", "--format=%s", c) for c in commits]
        msg = per.get(name) or default or (subjects[0] + "\n\nSquashed:\n" + "".join(f"- {t}\n" for t in subjects))
        plan.append((r, d, base, commits, msg))
    if problems:
        raise CudlError("nothing squashed:\n  " + "\n  ".join(problems))
    link_session(w)
    if not plan:
        print("nothing to squash (at most one commit per repo since its base)")
        return
    take_trailers(per.get("lab") or default)  # the lab's message below is its own
    for r, d, base, commits, msg in plan:
        # keep the old tip, then fold everything since the base into the index
        run(GIT + ["update-ref", "--stdin"], d, input=f"create {KEEP}{commits[-1]} {commits[-1]}\n", check=False)
        git(d, "reset", "-q", "--soft", base)
    cmd_commit(argparse.Namespace(
        message=[f"{r.name}={m}" for r, _, _, _, m in plan] + [f"lab={per.get('lab') or 'cudl: squash ' + ', '.join(r.name for r, *_ in plan) + ' in ' + feat}"],
        all=False, all_files=False, any_branch=False, no_memory=False, lab=None))
    kids = lab_children(w, feat)
    if kids:
        print(f"note: {', '.join(kids)} {'is' if len(kids) == 1 else 'are'} stacked on {feat}, whose commits were just "
              f"replaced: `cudl sync -f <child> --rebase` moves a child's own commits onto them")


def resolve_generated(top, conflicts, repos, gitlinks=True):
    """Resolve the conflicts cudl owns: submodule pointers, the generated index, and journal.md, which
    both sides append to."""
    paths = {r.path for r in repos.values()}
    remaining = []
    for c in conflicts:
        if c in paths and gitlinks:
            git(top, "add", c)
        elif c == "journal/INDEX.md":
            build_index(top)
            git(top, "add", c)
        elif c == "journal.md" and union_resolve(top, c):
            print("lab: journal.md: both sides' entries kept (a union merge); check where they meet")
        elif (got := log_side(top, git(top, "ls-files", "-u", "-z", "--", c).split("\0"), c, "HEAD", "MERGE_HEAD")):
            git(top, "update-index", "--cacheinfo", f"{got[0]},{got[1]},{c}")
            git(top, "checkout", "--", c)
        else:
            remaining.append(c)
    return remaining


def log_side(top, entries, path, ours, theirs):
    """(mode, blob) of the newer side of a conflicted session log, from its index entries (`mode sha
    stage<TAB>path`): the side whose history (`ours` or `theirs`, refs) had the other side's version. A log
    copied from one branch to the other (`finish --keep`'s copy in main) and committed again where it
    came from conflicts only that way. None for anything else."""
    if not (path.startswith("journal/sessions/") and path.endswith(".md")):
        return None
    stages = {}
    for entry in entries:
        meta, _, p = entry.partition("\t")
        if p == path and len(meta.split()) == 3:
            mode, sha, n = meta.split()
            stages[n] = mode, sha

    def had(ref, blob):
        out = git(top, "log", "--raw", "--no-abbrev", "--no-renames", "--format=", ref, "--", path, check=False)
        return blob in {x for line in out.splitlines() for x in line.split()[2:4]}

    if not {"2", "3"} <= set(stages):
        return None
    if had(ours, stages["3"][1]):
        return stages["2"]
    if had(theirs, stages["2"][1]):
        return stages["3"]
    return None


def union_blob(top, entries, path):
    """(mode, blob) of git's union (merge=union) of a conflicted file's sides, from its index entries
    (`mode sha stage<TAB>path`, as `ls-files -u` and `merge-tree` list them); None unless the base and
    both sides have it."""
    stages = {}
    for entry in entries:
        meta, _, p = entry.partition("\t")
        if p == path:
            mode, sha, n = meta.split()
            stages[n] = mode, sha
    if set(stages) != {"1", "2", "3"}:
        return None
    return stages["2"][0], git(top, "merge-file", "--object-id", "--union", stages["2"][1], stages["1"][1],
                               stages["3"][1])


def union_resolve(top, path):
    """A content conflict in this file, resolved as git's union of both sides; False, and left as it
    is, unless the base and both sides have it."""
    got = union_blob(top, git(top, "ls-files", "-u", "-z", "--", path).split("\0"), path)
    if not got:
        return False
    git(top, "update-index", "--cacheinfo", f"{got[0]},{got[1]},{path}")
    git(top, "checkout", "--", path)
    return True


def add_all(top):
    """Stage every lab change but what's untracked under code/ (code_strays); returns that."""
    strays = code_strays(top)
    git(top, "add", "-A", "--", ".", *[f":(exclude,literal){p}" for p in strays])
    return strays


def check_clean(fw, what, ignore=()):
    """Nothing uncommitted in a feature worktree but the lab paths in `ignore`."""
    problems = []
    for r in fw.repos().values():
        d = fw.top / r.path
        if is_checkout(d) and porcelain(d):
            problems.append(f"{r.name} has uncommitted changes")
    ignore = {*ignore, *code_strays(fw.top)}
    if [p for _, _, p in status_entries(fw.top) if p.rstrip("/") not in ignore]:
        problems.append("the lab has uncommitted changes (or unrecorded code commits)")
    if problems:
        raise CudlError(f"{what}: commit first (cudl commit):\n  " + "\n  ".join(problems))


def conflict_markers(f):
    """A conflict's markers left in a file."""
    try:
        return bool(re.search(r"^(<{7}|>{7})( |$)", f.read_text(errors="replace"), re.M))
    except OSError:
        return False


def follow_pins(w, repos, ref=None, name=None):
    """Each repo the feature doesn't own (checked out detached) to the lab's pin: the index's, or ours in
    a gitlink conflict; a pin `ref` had and has since left (an earlier merge's leftover, never the
    feature's own) becomes ref's. Git moves no checkout in a merge, and a commit of everything stages
    the checkouts: one left behind would put an older pin back. A checkout at a commit the lab never
    pinned is the user's (`commit` records it) and stays; so does one with changes in it, with a line.
    `repos` as read before a merge: a conflicted .gitmodules yields none. Under the lab lock."""
    for r in repos.values():
        d = w.top / r.path
        if not is_checkout(d) or head_branch(d):
            continue
        stages = index_pins(w.top, r.path)
        pin = older = stages.get("0") or stages.get("2")
        if not pin:
            continue
        if ref and stale_pin(w.top, ref, r.path, pin):
            pin = pinned(w.top, r.path, ref)
        cur = head_sha(d)
        if cur != pin and cur not in history_pins(w.top, "HEAD", r.path):
            continue
        if pin != older:
            print(f"{r.name}: {short(older)} is an older pin of {name or ref}'s; taking its {short(pin)}")
        if cur != pin:
            # untracked files go along; changes to tracked ones, or one the checkout would overwrite, stop it
            if busy(d) or porcelain(d, untracked=False) or \
                    run(GIT + ["checkout", "-q", "--detach", pin], d, check=False).returncode:
                print(f"{r.name}: left at {short(cur)}, not the lab's pin {short(pin)}, for the changes in it; "
                      f"the lab records {short(cur)} until it moves (git -C {d} checkout --detach {short(pin)})")
                continue
            print(f"{r.name}: pinned at {short(pin)}")
        if stages.get("0") != pin:
            git(w.top, "add", "--", r.path)


def record_moved_pins(w, why):
    """Record, in a commit of just those gitlinks, the code repos whose HEAD moved on this worktree's
    own branch (the session end's rule): they're commits already, only the lab lags behind. A
    pathspec commit, nothing staged first: if it fails, the index is as it was."""
    with lab_lock(w):
        if busy(w.top):
            return []
        record = pins_to_record(w)
        if not record:
            return []
        paths = [r.path for r in record]
        trailers = [x for r in record for x in
                    ("--trailer", f"Code: {r.name} {head_branch(w.top / r.path)} {short(head_sha(w.top / r.path))}")]
        old = pinned_head(w.top)
        git_retry(w.top, "commit", "-q", "-m", trailed(f"cudl: pins {', '.join(r.name for r in record)} (before {why})"),
                  *trailers, "--", *paths)
        keep_since(w, old)
    print(f"lab: recorded the pins of {', '.join(r.name for r in record)}")
    return record


def clean_problems(fw, skip=(), owned=True):
    """What stops a sync or finish: uncommitted work, an operation in progress. Moved pins that
    `record_moved_pins` would record don't count, nor what's untracked under code/ (code_strays), nor the
    paths in `skip` (log_leftovers: the caller commits those); nor, without `owned`, the code repos the
    feature owns (a lab-only sync neither reads nor moves them)."""
    problems = []
    for r in fw.repos().values():
        d = fw.top / r.path
        if not is_checkout(d) or (not owned and head_branch(d) == fw.feature):
            continue
        what = busy(d)
        if what:
            problems.append(f"{r.name} has {what} in progress (finish or abort it: git -C {d} status)")
        elif porcelain(d):
            problems.append(f"{r.name} has uncommitted changes")
    recordable = {r.path for r in pins_to_record(fw)}
    skip = {*skip, *code_strays(fw.top)}
    what = busy(fw.top)
    if what:
        problems.append(f"the lab has {what} in progress")
    else:
        changed = list(dict.fromkeys(p for _, _, p in status_entries(fw.top)
                                     if p not in recordable and p.rstrip("/") not in skip))
        if changed:
            problems.append(f"the lab has uncommitted changes: {', '.join(changed[:4])}" + (" …" if len(changed) > 4 else "")
                            + logs_hint(fw, [c for c in changed if c.startswith("journal/sessions/")]))
    return problems


def logs_hint(fw, logs):
    """Whose these uncommitted session logs are, and what commits them."""
    me, says = current_session(fw), []
    for p in logs:
        fm = readable_frontmatter(fw.top / p) if (fw.top / p).is_file() else {}
        s = fm.get("session")
        if not s:
            continue
        says.append("this session's log: `cudl commit` it first" if s == me else
                    f"session {s[:8]}'s log: it is running there; its `cudl commit`, or its end, commits it")
    return f" ({'; '.join(dict.fromkeys(says))})" if says else ""


def cmd_sync(a):
    w = Lab.find()
    require_feature(w)
    if a.lab_only and (a.rebase or a.reparent):
        raise CudlError("--lab-only leaves the code and the parent records as they are: run --rebase or "
                        "--reparent on its own")
    sync_feature(w, rebase=a.rebase, force=a.force, reparent_abandoned=a.reparent, lab_only=a.lab_only)


def rehearse_sync(w, feat, targets, follows, main_branch, lab=True, rebases=False):
    """The merges the sync is about to make, rehearsed before the first write so that none stops it
    half-way: each code repo's merge (`targets`, those not already merged), in the order they're made,
    with `git merge-tree`, after `rebases` if any; and, with `lab`, an untracked file where the lab
    merge adds a path (git would refuse to start it). The first code merge to conflict with nothing
    merged before it stops in place, to be resolved there, as it always did, and so does the lab
    merge, the last, with its pins and index resolved. Refuses with what conflicts and the way on.
    Writes objects at most."""
    problems, repos, merged = [], w.repos(), rebases
    for name, (base, sha) in targets.items():
        d = w.top / repos[name].path
        if is_ancestor(d, sha, feat):
            continue
        p = run(GIT + ["merge-tree", "--write-tree", "--name-only", "--no-messages", feat, sha], d, check=False)
        if p.returncode > 1:
            raise CudlError(f"nothing synced: git couldn't rehearse {name}'s merge of {base}: "
                            f"{(p.stderr or p.stdout).strip()}")
        if p.returncode == 1:
            if not merged:
                break  # the sync stops there, in the merge, with nothing merged before it
            files = p.stdout.split("\n\n")[0].splitlines()[1:]
            problems.append(f"{name}: merging {base} would conflict in {', '.join(files[:5])}"
                            f"{' …' if len(files) > 5 else ''}, after the merges before it: merge it where it is "
                            f"(git -C {d} merge {base}), resolve, `cudl commit -a -m …`, then sync again")
        merged = True
    else:
        if lab and not is_ancestor(w.top, follows, "HEAD"):
            p = run(GIT + ["merge-tree", "--write-tree", "--no-messages", "HEAD", follows], w.top, check=False)
            if p.returncode > 1:
                raise CudlError(f"nothing synced: git couldn't rehearse the lab's merge of {main_branch}: "
                                f"{(p.stderr or p.stdout).strip()}")
            tree = p.stdout.split("\n", 1)[0].strip()
            added = git(w.top, "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", "HEAD", tree,
                        check=False).split("\0") if tree else []
            in_way = []
            for a in filter(None, added):
                parts = Path(a).parts
                # the path, or a file where a directory on the way to it goes: untracked, not ignored (git
                # replaces ignored files, and a tracked one the merge removes)
                for q in [str(Path(*parts[:i + 1])) for i in range(len(parts))]:
                    if git(w.top, "ls-files", "--others", "--exclude-standard", "-z", "--", q, check=False):
                        in_way.append(a)
                        break
            if in_way:
                problems.append(f"the lab: merging {main_branch} adds {', '.join(in_way[:5])}, where this worktree "
                                f"has untracked files: move them aside, then sync again")
    if problems:
        code = any(not x.startswith("the lab:") for x in problems)
        raise CudlError("nothing synced:\n  " + "\n  ".join(problems)
                        + ("\nor, for main's lab changes alone (an upgrade): cudl sync --lab-only" if code else ""))


def sync_feature(w, rebase=False, force=False, reparent_abandoned=False, link=True, lab_only=False):
    """Bring a feature up to date with what it follows: its parent while that's live, else the
    integration branches and main. Every check comes before the first write, and every merge is
    rehearsed (rehearse_sync); with `rebase`, a child of a rewritten parent has its own commits moved
    onto it (see rebase_checks). With `lab_only`, only the lab: the code branches it owns, and what
    records their relation to a parent, wait for a full sync."""
    feat = w.feature
    repos = w.repos()
    problems = clean_problems(w, skip=log_leftovers(w), owned=not lab_only)
    if problems:
        raise CudlError("sync: commit first (cudl commit):\n  " + "\n  ".join(problems))
    # a commit that can't be signed stops it partway: a probe before the first write, for the lab and for
    # each repo the feature owns (its merges and rebases commit there) that signs another way
    signers = {}
    for d in [w.top, *(w.top / r.path for r in repos.values() if head_branch(w.top / r.path) == feat and not lab_only)]:
        how = git(d, "config", "--get-regexp", r"^(commit\.gpgsign|gpg\..*|user\.signingkey)$", check=False)
        signers.setdefault(how, d)
    for d in signers.values():
        check_signing(d, "nothing was synced")
    parent = lab_parent(w, feat)
    state, done = parent_end(w, feat)
    if state == "abandoned" and not reparent_abandoned:
        raise CudlError(f"{parent}, which {feat} is stacked on, was abandoned (or its finish is no longer on "
                        f"main). {feat} still contains its commits. To go on without it: cudl sync --reparent "
                        f"(then drop its commits by hand if they shouldn't be merged), or abandon {feat} too")
    stacked = stacked_repos(w, feat, parent, state, done) if parent and not lab_only else []
    bad = [s for s in stacked if s.state == "tangled" or (s.state == "rewritten" and not rebase)]
    if bad:
        raise CudlError(f"nothing synced: {parent} was rewritten since {feat} last took it in\n  "
                        + "\n  ".join(rewrite_advice(feat, parent, s) for s in bad))
    todo = [s for s in stacked if s.state == "rewritten"]
    problems = [p for p in (rebase_checks(s, feat, force) for s in todo) if p]
    if problems:
        raise CudlError("nothing rebased:\n  " + "\n  ".join(problems))
    rehearsed = {s.repo.name: rebase_verdict(s, feat) for s in todo}  # every verdict before any write
    main_branch = f"feat/{parent}" if parent and state == "live" else (head_branch(w.main) or "main")
    # resolved once: what's checked is what's merged (a parent made again meanwhile waits for the next sync)
    follows = git(w.top, "rev-parse", f"refs/heads/{main_branch}")
    twins = remade_commits(w.top, f"refs/heads/feat/{feat}", follows)  # what it follows was re-signed
    published = []
    if twins:
        _, walk, _, why = remake_plan(w.top, feat, follows, twins, main_branch)
        if why:
            raise CudlError(f"nothing synced: {why}")
        published = remake_published(w.top, feat, follows, twins, walk)
        if published and not force:
            raise CudlError(f"nothing synced: {main_branch}'s lab commits were made again (re-signed?), so "
                            f"feat/{feat}'s own go onto the new copies, but {', '.join(published)} holds what "
                            f"that replaces: it rewrites what others may have; --force if that's intended")
    targets = {}  # what to merge, resolved once: a branch moving meanwhile doesn't change what's recorded
    for r in repos.values():
        d = w.top / r.path
        if is_checkout(d) and head_branch(d) == feat and not lab_only:
            s = next((s for s in stacked if s.repo.name == r.name), None)
            base = s.onto if s else base_of(d, feat, r)
            why = base_problem(d, r, base)
            if why:
                raise CudlError(f"nothing synced: {r.name}'s base: {why}; then `cudl reparent -f {feat} --base "
                                f"{r.name}=<branch>` (where it went, if it was a feature that finished)")
            # the parent's tip as classified above: what the rebase went onto is what gets recorded
            sha = (s.onto_sha if s else None) or run(GIT + ["rev-parse", "-q", "--verify",
                                                           f"refs/heads/{base}^{{commit}}"], d, check=False).stdout.strip()
            if not sha:
                raise CudlError(f"nothing synced: {r.name}'s base {base} isn't a commit")
            targets[r.name] = (base, sha)

    # the repos a rebase moves aren't merged; the lab after a remade parent merges from other bases than now
    rehearse_sync(w, feat, {n: t for n, t in targets.items() if n not in {s.repo.name for s in todo}},
                  follows, main_branch, lab=not twins, rebases=bool(todo))

    # writes from here on
    adopt_legacy(Lab(w.main))  # freezes the judgements made above (ids for features made before them)
    if link:
        link_session(w)
    commit_leftover_logs(w, "syncing")
    record_moved_pins(w, "sync")
    old = pinned_head(w.top)
    for s in todo:
        _, refs = published_commits(s, feat)
        leases = {ref: git(s.dir, "rev-parse", f"refs/remotes/{ref}") for ref in refs}
        old_tip = rebase_stacked(s, feat, rehearsed[s.repo.name])
        s.state, s.target = "rebased", s.onto_sha
        print(f"{s.repo.name}: rebased {feat}'s own commits onto {s.onto} (old tip {short(old_tip)} kept)")
        for ref, sha in leases.items():
            remote, _, branch = ref.partition("/")
            if branch == feat:
                print(f"  {ref} has the old commits; to replace them (yours to run): "
                      f"git -C {s.dir} push --force-with-lease={feat}:{sha} {remote} {feat}")
            else:
                print(f"  {ref} also has the old commits")
    for s in stacked:
        if s.state == "rebased":  # by --rebase just now, by hand, or by a --rebase that stopped and was continued
            was = git(s.dir, "config", f"branch.{feat}.cudlrebasefrom", check=False)
            onto = git(s.dir, "config", f"branch.{feat}.cudlrebaseonto", check=False)
            last = git(s.dir, "config", f"branch.{feat}.cudlparenttip", check=False)
            if s not in todo and was and onto == s.target and last:  # a --rebase that stopped, continued by hand
                expected = net_result(s.dir, last, onto, was)
                if expected and expected != git(s.dir, "rev-parse", f"refs/heads/{feat}^{{tree}}"):
                    print(f"note: {s.repo.name}: the continued rebase gives a different result than {s.onto} plus "
                          f"{feat}'s earlier changes; worth a look: git -C {s.dir} diff {short(expected)} {feat}")
            git(s.dir, "config", f"branch.{feat}.cudlparenttip", s.target)
            forget_rebase(s.dir, feat)
    if parent and state != "live" and not lab_only:
        # the parent is finished (or given up): every stacked repo passed the checks above
        for s in stacked:
            git(s.dir, "config", f"branch.{feat}.cudlbase", s.onto)
            git(s.dir, "config", "--unset", f"branch.{feat}.cudlparenttip", check=False)
        for key in ("cudlparent", "cudlparentid", "cudlparentdone"):
            git(w.main, "config", "--unset", f"branch.feat/{feat}.{key}", check=False)
        print(f"{parent} is {'finished' if state == 'completed' else 'abandoned'}: "
              f"{feat} now follows {', '.join(sorted({s.onto for s in stacked})) or 'the integration branches'} and main")
        parent = None
    kids = lab_children(w, feat)
    if todo and kids:
        print(f"note: {', '.join(kids)} {'is' if len(kids) == 1 else 'are'} stacked on {feat}, which was just "
              f"rebased: `cudl sync -f <child> --rebase` there")
    elif twins and kids:
        print(f"note: {', '.join(kids)} {'is' if len(kids) == 1 else 'are'} stacked on {feat}, whose lab commits "
              f"are made again: `cudl sync -f <child>` there puts {'its' if len(kids) == 1 else 'their'} own on them")
    for r in repos.values():
        if r.name not in targets:
            continue
        d = w.top / r.path
        base, sha = targets[r.name]
        if not is_ancestor(d, sha, feat):
            p = run(GIT + ["merge", "--no-edit", "-m", f"Merge branch '{base}' into {feat}", sha], d, check=False)
            if p.returncode != 0:
                raise CudlError(f"merge conflict in {r.path} ({base} into {feat}): resolve it there, "
                                f"then `cudl commit -a -m ...` and rerun cudl sync")
            print(f"{r.name}: merged {base}")
        if (parent and base == parent) or feature_live(w, base):  # a feature base: what it took, to see a rewrite
            git(d, "config", f"branch.{feat}.cudlparenttip", sha)
    with lab_lock(w):
        if twins:  # the tip now, with the logs and pins committed above: they're its own too
            was, n = remake_lab(w.top, feat, follows, twins, main_branch)
            print(f"lab: {len(twins)} commits of {main_branch} were made again (re-signed?) since {feat} took them "
                  f"in: its own {n} are now on the new copies (old tip {short(was)}, no file changed)")
            for ref in published:
                print(f"  {ref} has the old commits")
        merging = not is_ancestor(w.top, follows, "HEAD")
        p = run(GIT + ["merge", "--no-edit", "-m", trailed(f"Merge branch '{main_branch}' into feat/{feat}"), follows],
                w.top, check=False) if merging else None
        if merging and p.returncode != 0 and not git_ok(w.top, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
            # git didn't start it (an untracked file where main has one, say): nothing to resolve or commit
            raise CudlError(f"lab: git didn't start merging {main_branch}, so nothing of that merge is written:\n"
                            f"{(p.stderr or p.stdout).strip()}\n"
                            f"once that's fixed (a file in the way: move it aside), rerun cudl sync")
        follow_pins(w, repos, follows, main_branch)  # before the merge is committed or stops: whatever commits it records these pins
        if merging:
            if p.returncode != 0:
                remaining = resolve_generated(w.top, conflicted(w.top), repos)
                if remaining:
                    raise CudlError(f"lab merge conflicts in: {', '.join(remaining)}\n"
                                    f"resolve them, then `cudl commit -m ...`")
                git(w.top, "commit", "-q", "--no-edit", "--cleanup=strip")  # without git's `# Conflicts:` list
            print(f"lab: merged {main_branch}")
        for r in w.repos().values():  # read again: the merge brings a repo main added since
            if not is_checkout(w.top / r.path):
                try:
                    pin = check_out_pinned(w, w.top, r)
                except CudlError as e:
                    print(f"note: {r.name} isn't checked out here: {e}", file=sys.stderr)
                    continue
                print(f"{r.name}: checked out at {short(pin)}, pinned (`cudl take {r.name}` to work on it)")
        build_index(w.top)
        add_all(w.top)
        if has_staged(w.top):
            git(w.top, "commit", "-q", "-m", trailed(f"cudl: sync {feat} with {main_branch}"))
    keep_since(w, old)
    if lab_only:
        for r in repos.values():
            d = w.top / r.path
            if is_checkout(d) and head_branch(d) == feat:
                base = follow_base(w, feat, r, d)  # where the parent went, once it's gone
                n = run(GIT + ["rev-list", "--count", f"{feat}..{base}"], d, check=False).stdout.strip()
                if n and n != "0":
                    print(f"lab-only: {r.name}'s base {base} not merged ({n} commit{'s' if n != '1' else ''}; "
                          f"`cudl sync` merges it)")
    print("in sync")


# What a session started from another mustn't inherit, or it passes for that one's subagent: the session
# ids cudl reads, and what Claude Code sets in its shells to mark what runs there as its own.
OPEN_CLEAR = PARENT_ENV + ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION")


def cmd_open(a):
    w = Lab.find()
    top = w.feature_top(a.feature)
    if not top.is_dir():
        raise CudlError(f"no feature {a.feature}")
    if a.prompt and a.command:
        raise CudlError("--prompt is the agent's first prompt: with --command, put it in your command")
    # a new session, not a subagent of the one this may run in: under the cleared environment, the agent
    # with its prompt as arguments no shell reads (after `--`: a prompt is no option), or your command run
    # by your shell (it can be several, or a builtin of yours); tmux runs separate arguments as they are
    what = [os.environ.get("SHELL") or "/bin/sh", "-c", a.command] if a.command else \
        [AGENTS[a.agent], *(["--", a.prompt] if a.prompt else [])]
    argv = ["env", *(x for v in OPEN_CLEAR for x in ("-u", v)), *what]
    if a.print:
        print(f"cd {shlex.quote(str(top))} && {shlex.join(argv)}")
        return
    if not shutil.which("tmux"):
        raise CudlError(f"open starts the session in tmux, which isn't here: `cudl open {a.feature} --print` "
                        f"gives the command to run yourself")
    # a tmux session of its own, detached, so that it takes over no terminal: <lab>-<feature>, in characters
    # tmux keeps as they are (it changes `.` and `:`, and reads `#{…}`), so the name said is tmux's
    name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{w.main.name}-{a.feature}")
    go = f"tmux {'switch-client' if os.environ.get('TMUX') else 'attach'} -t '={name}'"  # quoted: zsh expands =word
    env = {k: v for k, v in os.environ.items() if k not in OPEN_CLEAR}
    if os.environ.get("TMUX"):
        # what tmux takes from the shell that runs it (update-environment: SSH_AUTH_SOCK, DISPLAY), as the
        # session this runs in has it now, not as an agent's long-lived shell does; a window had the session's
        for line in run(["tmux", "show-environment"], top, check=False, env=env).stdout.splitlines():
            k, eq, v = line.partition("=")
            if eq and k not in OPEN_CLEAR:
                env[k] = v
    elif run(["tmux", "list-sessions"], top, check=False, env=env).returncode != 0 and \
            any(v in os.environ for v in OPEN_CLEAR):
        raise CudlError(f"no tmux server runs, and one started from an agent's shell would keep its environment "
                        f"for every tmux session after it: start tmux yourself, then open again, or "
                        f"`cudl open {a.feature} --print` gives the command to run yourself")
    if run(["tmux", "has-session", "-t", f"={name}"], top, check=False, env=env).returncode == 0:
        raise CudlError(f"tmux session {name} is already there: {go}\n"
                        f"(another session beside it, by hand: `cudl open {a.feature} --print`)")
    run(["tmux", "new-session", "-d", "-s", name, "-n", a.feature, "-c", str(top), *argv], top, env=env)
    time.sleep(0.3)  # a command that fails (not on tmux's PATH, a mistake in -c) ends its session at once
    if run(["tmux", "has-session", "-t", f"={name}"], top, check=False, env=env).returncode != 0:
        raise CudlError(f"tmux session {name} ended at once: `cudl open {a.feature} --print` gives its command, "
                        f"to run where you can see why")
    print(f"opened tmux session {name}, detached: {go}")


def push_remote(d, branch, override=None):
    """Where a branch goes: only where it says (or you say); a branch with no remote isn't pushed,
    so a branch of your own can't land on upstream by default."""
    return override or (git(d, "config", f"branch.{branch}.pushRemote", check=False)
                        or git(d, "config", f"branch.{branch}.remote", check=False)
                        or git(d, "config", "remote.pushDefault", check=False))


# Lines that say an agent wrote something, which nothing published may carry (the user's rule in every
# lab): a session trailer (`Claude-Session:`, `Codex-Session:`), a Co-Authored-By naming an agent,
# a session link on its own line, Claude Code's "Generated with" footer; anywhere in a message but its
# subject (which may talk about them).
SESSION_TRAILER_RE = re.compile(r"^\s*(?:Claude|Codex|Claude-Code)-Session:\s*\S", re.I)
AGENT_COAUTHOR_RE = re.compile(r"^\s*Co-Authored-By:\s*(?:(?:Claude|Codex)\s*<|[^<]*<(?:noreply@anthropic\.com|[^>]*@openai\.com)>)", re.I)
SESSION_LINK_RE = re.compile(r"^\s*<?(?:https?://)?claude\.ai/code/session_\S*\s*$", re.I)
GENERATED_RE = re.compile(r"^\W*Generated with \[?Claude Code", re.I)


def agent_lines(text, anywhere=False):
    """The lines of a commit message, but its subject (a subject may talk about trailers), or, `anywhere`,
    of a text to post, that say an agent wrote it."""
    lines = text.splitlines()[0 if anywhere else 1:]
    return list(dict.fromkeys(l.strip() for l in lines if SESSION_TRAILER_RE.match(l) or AGENT_COAUTHOR_RE.match(l)
                              or SESSION_LINK_RE.match(l) or GENERATED_RE.match(l)))


def unpublished_agent_lines(r, d, branch):
    """[problem] of the commits `branch` would publish (on no remote-tracking branch) that say an agent
    wrote them; None when the repo has no remote-tracking branch to tell what is published."""
    if not git(d, "for-each-ref", "--count=1", "--format=x", "refs/remotes", check=False):
        return None
    out = []
    for sha in git(d, "rev-list", branch, "--not", "--remotes", "--", check=False).splitlines():
        msg = git(d, "log", "-1", "--format=%B", sha, check=False)
        bad = agent_lines(msg)
        if bad:
            out.append(f"{r.name} {sha[:10]} ({msg.splitlines()[0][:60] if msg else ''}): {bad[0]}")
    return out


def cmd_push(a):
    w = Lab.find()
    main = Lab(w.main)
    if a.feature:
        top = main.feature_top(a.feature)  # a name, not a path
        if a.feature == "main" or not top.is_dir():
            raise CudlError(f"no feature {a.feature}")
        held = private_in(main, a.feature)
        if held:
            raise CudlError(f"nothing pushed: {a.feature} holds private work ({held} is marked private): "
                            f"`cudl private {held} --off` once it may go public")
        items = [(r, top / r.path, a.feature) for r in main.repos().values()
                 if head_branch(top / r.path) == a.feature]
        print(f"feature {a.feature}: its code branches (the lab stays local)")
    else:
        items = [(r, main.top / r.path, r.branch) for r in main.repos().values()]
        print("the integration branches (feature branches: cudl push --feature <name>; the lab stays local)")
    pushes, problems = [], []
    for r, d, branch in items:
        remote = push_remote(d, branch, a.remote)
        if not remote:
            print(f"  {r.name}: {branch} has no push remote; skipped (--remote <name>, or "
                  f"git -C {d} config branch.{branch}.pushRemote <remote>)")
            continue
        found = unpublished_agent_lines(r, d, branch)
        if found is None:
            print(f"  {r.name}: no remote-tracking branches, so what {branch} would publish can't be told: not "
                  f"checked for agent lines (fetch first)")
        problems += found or []
        pushes.append((d, ["git", "-C", str(d), "push", "--no-follow-tags", remote, branch]))  # branches only
    if a.feature:
        for repo, link in sorted(pr_links(top, a.feature).items()):
            t = top / link["text"] if link.get("text") else None
            if t and t.is_file():
                problems += [f"the PR text {link['text']}: {x}" for x in agent_lines(t.read_text(), anywhere=True)[:1]]
    if problems:
        raise CudlError("nothing pushed: what it would publish says an agent wrote it:\n  " + "\n  ".join(problems)
                        + "\ntake those lines out first (an amend, or a rebase of the commits; the text by hand)")
    for d, cmd in pushes:
        print("  " + " ".join(cmd))
        if a.yes:
            run(cmd, d)
    if not a.yes:
        print("(dry run: nothing pushed; pass --yes to push these)")


# --- upstream PRs: a feature's link to its PR, and its status read from GitHub (with `gh`, GETs only) ---

PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)/?\Z")
PRS_DIR = ".cudl/prs"
PR_SEEN = "cudl-pr-seen.json"


class GhError(CudlError):
    pass


class RateLimited(GhError):
    pass


def pr_links(top, label):
    """{repo: {url, push, text}} of a worktree's PR links (`.cudl/prs/<label>.json`)."""
    f = Path(top) / PRS_DIR / f"{label}.json"
    try:
        return json.loads(f.read_text()) if f.is_file() else {}
    except ValueError:
        raise CudlError(f"{f} is unreadable: fix or remove it")


def cmd_pr(a):
    w = Lab.find()
    if a.action == "link":
        return pr_link(w, a)
    return pr_status(w)


def pr_link(w, a):
    repos = w.repos()
    if a.repo not in repos:
        raise CudlError(f"unknown repo {a.repo}; known: {', '.join(repos) or 'none'}")
    if not a.remove:
        if not a.url or not PR_URL_RE.match(a.url):
            raise CudlError("a PR link is a GitHub pull request's url: https://github.com/<owner>/<name>/pull/<n>")
        text = None
        if a.text:
            t = (w.top / a.text).resolve()
            if not t.is_file() or w.top.resolve() not in t.parents or (w.top / "code").resolve() in t.parents:
                raise CudlError(f"--text {a.text}: not a file of the lab (outside code/)")
            text = str(t.relative_to(w.top.resolve()))  # relative: the lab can move
        d = w.top / repos[a.repo].path
        branch = head_branch(d) if is_checkout(d) else None
        remote = push_remote(d, branch) if branch else None
        link = {"url": a.url, "push": a.push or (f"{remote}/{branch}" if remote else None), "text": text}
    rel = f"{PRS_DIR}/{w.label}.json"
    with lab_lock(w):  # read, change and commit together: another session may link another repo meanwhile
        links = pr_links(w.top, w.label)
        if a.remove:
            if a.repo not in links:
                raise CudlError(f"{w.label} has no PR link for {a.repo}")
            del links[a.repo]
            what = f"pr: {w.label} no longer links {a.repo}'s PR"
        elif links.get(a.repo) == link:
            print(f"{w.label}'s {a.repo} is linked to {a.url} already")
            return
        else:
            links[a.repo] = link
            what = f"pr: {w.label}'s {a.repo} is {a.url}"
        (w.top / PRS_DIR).mkdir(parents=True, exist_ok=True)
        (w.top / rel).write_text(json.dumps(links, indent=2, sort_keys=True) + "\n")
        states = changed_paths(w.top, rel)
        if states:
            commit_selected(w.top, [rel], states, what)
    print(what)


def gh_get(path, paginate=False):
    """`gh api` with GET, never with fields (which would make it a POST); paginated pages slurped into
    one list. A rate limit is its own error: the run stops."""
    args = ["gh", "api", "--method", "GET", *(["--paginate", "--slurp"] if paginate else []), path]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        raise CudlError("pr status reads GitHub with gh, which isn't installed (https://cli.github.com)")
    except subprocess.TimeoutExpired:
        raise GhError(f"gh api {path}: no answer in 120 s")
    if p.returncode:
        msg = (p.stderr or p.stdout).strip().splitlines()[-1:] or [f"exit {p.returncode}"]
        raise (RateLimited if "rate limit" in msg[0].lower() else GhError)(f"gh api {path}: {msg[0]}")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise GhError(f"gh api {path}: not JSON")


def gh_list(path, key=None):
    """Every item of a paginated list endpoint (a page is a list, or a dict holding `key`'s list)."""
    return [x for page in gh_get(path, paginate=True) for x in (page.get(key, []) if key else page)]


def pr_checks(o, n, ref):
    """(passing, failing, pending) names of the check runs and commit statuses on a commit."""
    ok, fail, pend = [], [], []
    for r in gh_list(f"repos/{o}/{n}/commits/{ref}/check-runs", "check_runs"):
        c = r.get("conclusion")
        (pend if r.get("status") != "completed" or c is None else
         ok if c in ("success", "neutral", "skipped") else fail).append(r.get("name") or "?")
    for st in gh_list(f"repos/{o}/{n}/commits/{ref}/status", "statuses"):
        {"success": ok, "pending": pend}.get(st.get("state"), fail).append(st.get("context") or "?")
    return ok, fail, pend


def pr_report(main, label, top, repo, link, since, finished=False):
    """The lines `pr status` prints for one link, and the time its comments were read from (None for a
    finished feature's link: only its state and whether the integration branch holds it are read)."""
    o, n, num = PR_URL_RE.match(link["url"]).groups()
    started = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    pr = gh_get(f"repos/{o}/{n}/pulls/{num}")
    state = "merged" if pr.get("merged") else "draft" if pr.get("draft") and pr.get("state") == "open" else pr.get("state")
    head, base = pr["head"]["sha"], pr["base"]["ref"]
    out = [f"{label} · {repo} · {link['url']} · {state}: {pr.get('title', '')}"]
    repos = Lab(top).repos()
    d = top / repos[repo].path if repo in repos else None
    if finished:
        if d and is_checkout(d) and repos[repo].branch and git_ok(d, "cat-file", "-e", f"{head}^{{commit}}"):
            b = repos[repo].branch
            out.append(f"  {b} {'holds' if is_ancestor(d, head, b) else 'doesn' + chr(39) + 't hold'} its head {head[:10]}")
        return out, None
    out.append(f"  base {base}; head {(pr['head'].get('repo') or {}).get('full_name', '?')}:{pr['head'].get('ref')} "
               f"{head[:10]}" + (f"; pushed as {link['push']}" if link.get("push") else ""))
    latest, bodies = {}, []
    for r in gh_list(f"repos/{o}/{n}/pulls/{num}/reviews"):
        who, st = (r.get("user") or {}).get("login", "?"), r.get("state") or ""
        if st and st != "PENDING" and not (st == "COMMENTED" and latest.get(who) in ("approved", "changes requested")):
            latest[who] = st.lower().replace("_", " ")  # a thread reply (a COMMENTED review) keeps the verdict
        if (r.get("body") or "").strip() and (not since or (r.get("submitted_at") or "") >= since):
            bodies.append({"user": r.get("user"), "updated_at": r.get("submitted_at"), "body": r["body"]})
    if latest:
        out.append("  reviews: " + ", ".join(f"{u}: {s}" for u, s in sorted(latest.items())))
    q = f"?since={since}" if since else ""
    comments = sorted(gh_list(f"repos/{o}/{n}/issues/{num}/comments{q}") + gh_list(f"repos/{o}/{n}/pulls/{num}/comments{q}")
                      + bodies, key=lambda c: c.get("updated_at") or c.get("created_at") or "")
    if not comments:
        out.append(f"  no new comments since this clone last checked ({since})" if since else "  no comments")
    else:
        shown = comments if since else comments[-5:]  # all the new ones: the place moves past them
        out.append(f"  {len(comments)} comment{'s' if len(comments) != 1 else ''} "
                   + (f"new or edited since this clone last checked ({since}):" if since else
                      f"(first check here{'; the latest 5' if len(comments) > 5 else ''}):"))
        for c in shown:
            first = next((l for l in (c.get("body") or "").splitlines() if l.strip()), "")
            out.append(f"    {(c.get('user') or {}).get('login', '?')}: {first[:100]}")
    ok, fail, pend = pr_checks(o, n, head)
    on_base = set()
    if fail:
        try:
            on_base = set(pr_checks(o, n, base)[1])
        except RateLimited:
            raise
        except GhError:
            pass
    out.append(f"  checks on the head (not the merge): {len(ok)} passing, {len(fail)} failing, {len(pend)} pending"
               + (": " + ", ".join(x + (f" (fails on {base} too)" if x in on_base else "") for x in fail) if fail else ""))
    if d is None or not is_checkout(d):
        out.append(f"  {repo} isn't checked out here: no local comparison")
    elif not git_ok(d, "cat-file", "-e", f"{head}^{{commit}}"):
        out.append(f"  the PR's head {head[:10]} isn't in this clone: unknown whether the branches here hold it "
                   f"(git -C {d} fetch <its remote>)")
    else:
        branch, local = head_branch(d) or "HEAD", head_sha(d)
        out.append("  " + ("the PR's head is this branch's" if local == head else
                           f"{branch} is ahead of the PR's head: not pushed" if is_ancestor(d, head, local) else
                           f"{branch} is behind the PR's head" if is_ancestor(d, local, head) else
                           f"{branch} and the PR's head have diverged") + f" ({branch})")
        feature = Lab(top).feature
        branches = [repos[repo].branch] + ([base_of(d, feature, repos[repo])] if feature else [])
        for b in dict.fromkeys(x for x in branches if x):
            if git_ok(d, "rev-parse", "-q", "--verify", f"refs/heads/{b}"):
                out.append(f"  {b} {'holds' if is_ancestor(d, head, b) else 'doesn' + chr(39) + 't hold'} it")
    return out, started


def pr_status(w):
    main = Lab(w.main)
    if w.feature:
        sources = [(w.label, w.top)]
    else:
        live = main.features()
        sources = [("main", main.main)] + [(f, main.main / "wt" / f) for f in live]
        sources += [(f"{p.stem} (finished)", main.main) for p in sorted((main.main / PRS_DIR).glob("*.json"))
                    if p.stem != "main" and p.stem not in live]
    seen_file = common_dir(main) / PR_SEEN
    try:
        seen = json.loads(seen_file.read_text())
    except (OSError, ValueError):
        seen = {}
    read, any_link = {}, False
    try:
        for label, top in sources:
            for repo, link in sorted(pr_links(top, label.split(" ")[0]).items()):
                any_link = True
                try:
                    lines, at = pr_report(main, label, top, repo, link, seen.get(link["url"]),
                                          finished=label.endswith("(finished)"))
                except RateLimited:
                    raise
                except GhError as e:
                    print(f"{label} · {repo} · {link['url']}: {e}")
                    continue
                print("\n".join(lines))
                if at:
                    read[link["url"]] = at
    except RateLimited as e:
        raise CudlError(f"GitHub's rate limit: {e}; stopped there (the links read before keep their place)")
    finally:
        if read:
            with lab_lock(main):
                try:
                    now = json.loads(seen_file.read_text())
                except (OSError, ValueError):
                    now = {}
                for url, at in read.items():  # a slower run finishing later never moves a place back
                    now[url] = max(now.get(url) or "", at)
                seen_file.write_text(json.dumps(now, indent=2, sort_keys=True) + "\n")
    if not any_link:
        print("no PR links here (cudl pr link [-f <feature>] <repo> <url>)")


def cmd_private(a):
    w = Lab.find()
    main = Lab(w.main)
    validate_name(a.name)
    if not (main.main / "wt" / a.name).is_dir():
        raise CudlError(f"no feature {a.name}")
    key = f"branch.feat/{a.name}.cudlprivate"
    if a.off:
        git(main.main, "config", "--unset", key, check=False)
        print(f"{a.name} is no longer marked private: finish and push take it")
    else:
        git(main.main, "config", key, "true")
        print(f"{a.name} is marked private: finish and push refuse it and the features stacked on it "
              f"(`cudl private {a.name} --off` once it may go public; the mark is this clone's, not the lab's)")


def hook_worktree_create(a):
    data = hook_input()
    name = data.get("name") or data.get("worktree_name")
    if not name:
        raise CudlError("WorktreeCreate: no worktree name in the hook input")
    os.chdir(hook_target(data))
    ns = argparse.Namespace(feature=name, repo=[], all=False, base=[], goal=None)
    top = cmd_new(ns, quiet=True)
    sid = data.get("session_id") or ""
    sf = session_file(top, sid, Lab(top).label) if SESSION_ID_RE.match(sid) else None
    if sf:  # a running session moves in (EnterWorktree; `claude -w` has no log yet): it works from here now
        with lab_lock(Lab(top)):
            update_frontmatter(sf, running_since=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    print(top)
