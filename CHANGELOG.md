# Changes

Releases are tagged `vX.Y.Z`. `cudl --version` says which one you run, and `.cudl/cudl --version`
which one a lab runs; a build between releases says `X.Y.Z+dev`, after the release it follows.

## 0.3.0 (2026-11-29)

From the labs' feedback since 0.2.0.

### New

- **`cudl sync --lab-only`** takes main's lab changes (an upgrade) into a feature without merging the
  code branches it owns: some features sit on an older base on purpose, and the merge of their code
  can conflict. `cudl upgrade` now suggests it for the features made before.
- **Upstream PRs** (my-little-eth-node's proposal, its first version): `cudl pr link` records a feature's
  pull request, `cudl pr status` reads it from GitHub with `gh` (read only: state, reviews, new comments,
  checks, whether the branches here hold its head), `cudl private` keeps a feature out of `finish` and
  `push`, and `cudl push` refuses commits (and a linked PR text) that say an agent wrote them.
- **`cudl summarize` and a `summarize` skill**: the logs of sessions that ended without a wrap get
  their prose. cudl prints a session's material from its transcript (the last compaction summary, the
  closing messages, within a budget); the agent writes. The session start mentions old ones.
- **`cudl reparent`** (block-building-lab's feedback): stack a feature on another one after it was made,
  when its code had to build there instead, or on none (`main`); `--base <repo>=<feature>` moves one
  repo's code only, the lab staying on its parent's notes. It rewrites what cudl records and says what
  the next `sync` and `finish` will do.
- **A home for scripts**: the template's AGENTS.md says a script whose output a note cites is committed
  beside the note, which gives the command; the wrap skill looks through the session's scratchpad for
  such scripts, which a reboot would otherwise take with it.
- **`--exclude` for `split` and `import-sessions`**: leave out another line of work sharing the repo
  (its notes directory, its worktree's sessions). A split branch with nothing left once excluded is
  named rather than imported empty.
- **The cudl skill's migration steps** list what `split` can't carry (ignored and untracked files, the
  repo's local agent files, scratchpad scripts), say to keep an old handoff that is a log in `notes/`,
  and give the steps to rename a code repo (the user's).

### Changed

- **`open` starts the session in a tmux session of its own,** `<lab>-<feature>`, detached, and says
  how to get there (`tmux attach`, or `switch-client` from inside tmux), instead of a window it switched
  your terminal to: when an agent opened a session for you, your keystrokes went to the new agent.
  It works outside tmux too, and leaves a tmux session of that name that is already there.
  `--prompt` gives the agent its first prompt. Inside tmux the new session gets the current session's
  environment (its SSH agent), as the window did; a session that ends at once is reported, not said
  to be open; and no tmux server is started from an agent's shell.

### Fixed

- `sync`: a lab merge git won't start (an untracked file where main now has one) stops with git's
  reason, instead of failing at its commit with "nothing added to commit". And with commit signing on,
  sync checks that signing works before it writes anything: a dead agent socket stopped it partway,
  reported as a merge conflict.
- `sync` rehearses its code merges before it writes anything: one that would conflict after another
  went through, or an untracked file where the lab merge adds one, refuses up front and names the
  files, instead of leaving the sync half done.
- `split --dry-run` reports while the lab has uncommitted changes (a running session's new log), and
  `split` takes `--trailer` for its two lab commits.
- `commit` took other sessions' work under its own name (four labs' feedback):
  - a memory file another running session wrote with a shell command (`cat > memory/x.md`), or
    through a subagent or a Codex it started: these count as that session's, as its file tools did;
  - `memory/MEMORY.md` with another session's line for a file it left: the index now waits with the
    file it links, so the committed index never points at a missing file, nor describes a version of
    one that isn't committed (a revised file the lab already held);
  - every untracked session log in the worktree, a running session's too: a session's whole commit
    takes its own logs and its subagents', and leaves the others' for their sessions.
  The memory commit on main names the session that made it.
- `finish` (stark-mempool-lab's feedback):
  - a lab merge that conflicts only on the pin of a repo the feature owns, whose feature side already
    holds main's, no longer stops with "run `cudl sync` first": the finish's code merge records it;
  - after `finish --keep`, a session's end brings main's copy of its log (and its subagents') in step
    with the kept worktree's, where the session went on writing it;
  - `finish --stack <top> --keep` says what to run instead (`finish <bottom> --keep`, then
    `finish --stack <top>`).
- `feedback`: an entry whose commit fails is taken out again, so the rerun records it once, not twice;
  it is written under the lab's lock, so another session's commit can't take it in first.
- `take` of a repo main added after a feature was made said only "unknown repo": it now names the
  syncs that bring it (`sync --lab-only`, for a stacked feature each level down to one that has it;
  `--reparent` where a parent was abandoned), then the take to run again (segmentation-lab's feedback).
- `status set` beside a `STATUS.md` the lab keeps by hand: the refusal now sends the agent to the lab's
  own way of keeping it rather than an edit in passing, and leaves the move to cudl's page to the user
  (segmentation-lab's feedback: sessions refused this way edited the page by hand at once).

### Upgrading

`git pull` in your clone (or `git checkout v0.3.0`), then in each lab `cudl upgrade`, and the
commit line it prints. A feature made before gets the new `.cudl/cudl` with `cudl sync --lab-only -f
<feature>`, which leaves the code branches it owns as they are (in a stack, the bottom first: a child
follows its parent's lab). The lab's `AGENTS.md`, skills and `.claude/settings.json` (allow rules for
`reparent`, `summarize` and `pr`) are updated where you haven't edited them; `upgrade` names what it
left. Nothing in the hooks changed: no Codex re-trust.

## 0.2.0 (2026-11-05)

From the labs cudl ran in since 0.1.0: their agents' feedback, and what broke in their syncs and
finishes.

### New

- **A status page.** `cudl status set [-f <feature>] <section> "<text>"` writes one worktree's part
  (Running, Waiting on you, Next, Open, Recently done, or any other section) as its own file under
  the main lab's `status/`, committed on main at once. cudl writes `STATUS.md` from all of them, with
  each feature's code and last session and the sessions running; `status clear` and `status page` for
  the rest. Each session writes only its own part, under the lab's lock.
- **Trailers on cudl's own lab commits.** `--trailer "<Token>: <value>"` on `commit`, `sync`,
  `finish`, `new`, `squash`, `status set` and `clear`, `feedback` and `add` ends every lab commit the
  command makes with it (pins, logs, the memory on main, sync's merge, finish's checkpoint and
  merge), and no code commit. `commit` also takes the trailers its lab message ends with (`-m
  lab=…`) for the other commits it makes. For a lab whose rule is that every lab commit carries the
  session's link.
- **Passing feedback on.** `cudl feedback` says that cudl never sends anything, and `cudl feedback
  --link <entry>`, once you removed anything private from the entry, prints a search of cudl's issues
  and a new issue filled in with it, for you to submit.
- **A version.** `cudl --version`, and `upgrade` says from which build a lab goes to which.

### Changed

- **`journal.md` no longer stops a merge.** A feature and main both append to it, so every sync or
  finish after both had done so stopped on a conflict. sync and finish now keep both sides' entries
  (git's union merge, with a note to look where they meet), and a new lab's `.gitattributes` has
  `journal.md merge=union`, so merges by hand do the same.
- **`upgrade` prints a commit of its own files alone** (`git add -A -- … && git commit -m 'cudl:
  upgrade' -- …`) instead of suggesting `cudl commit`, which took in whatever else the lab had under
  way. It says which files it changed, and asks for Codex's re-trust only when the hooks changed.
- **sync follows lab commits made again.** When a lab's commits are re-signed, a feature's own lab
  commits go onto the new copies (no file changes), instead of merging old and new copies.
- **What isn't a repo under `code/` stays out.** `commit` and `sync` no longer stage an untracked
  file or clone under `code/` (a build link, say); it doesn't stop a sync or finish, and a finish
  keeps it in `scratch/`.
- **Memory another session is writing stays its own.** A commit of main's `memory/` leaves a file that
  another running session wrote, and this one didn't, for that session's commit or end.
- **`new` checks signing first**, with a time limit for an SSH agent that never answers, and makes
  nothing when commits can't be signed.
- **sync and finish take a session's linked log as it is** when that session works there from
  elsewhere, instead of stopping on it; what still stops them says whose log it is.
- **The session start** gives a feature's paths absolute, and notes Go's VCS stamp when a code
  checkout has a `go.mod`.

### Fixed

- A feature no longer puts an older pin of main's back, for a repo it doesn't own: sync moves those
  checkouts before its lab merge is committed or stops, `commit` moves a checkout a merge left
  behind instead of recording it, and `finish` refuses to put one back.
- `new --from <parent>` with a repo main added after the parent was made.
- `feedback --link`: the search finds issues (the title's first six whole words), an entry is read
  from the main lab when run from a feature, and text given with `--link` is refused, not dropped.

### Upgrading

`git pull` in your clone (or `git checkout v0.2.0`), then in each lab `cudl upgrade`, and the
commit line it prints. A feature gets the new `.cudl/cudl` with `cudl sync -f <feature>`; sync also
merges each code repo's base into the feature's branch, so sync a feature whose code you hold back on
purpose by hand. Nothing in the hooks changed: no Codex re-trust. A lab made before 0.2.0 keeps its
`.gitattributes`; add `journal.md merge=union` to it for merges by hand (cudl's own don't need it).

## 0.1.0 (2026-10-06)

The first release: a lab holding the agents' memory, plans, notes and session journal beside the code
under development, the code repositories as submodules, features as worktrees at both levels, and
session hooks for Claude Code and Codex. What it does: `FEATURES.md`.
