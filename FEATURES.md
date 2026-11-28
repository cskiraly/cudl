# What cudl does

Everything cudl does, area by area. [README.md](README.md) introduces cudl and how you work with
it; [DESIGN.md](DESIGN.md) explains why it is built this way.

## The lab

- A private git repo per line of work. It holds memory, plans, notes, docs, handoffs and a session journal, with the code repos as submodules in `code/<repo>`.
- Each lab commit pins the code commits it describes, with a `Code:` line per repo in the commit message.
- Code repos stay code-only, so publishing is a plain push of the code branch with nothing to strip.
- `cudl init`, `cudl add <repo> <url> -b <branch>`, plus `cudl setup` and `cudl upgrade` for maintenance. Renaming a code repo is yours too: the cudl skill gives the steps (keep the lab's name and change its address, or add it again under the new name and take the old one out, whose git directory stays for the old pins). `upgrade` is yours to run (agent sandboxes refuse it, since it rewrites the agents' instructions); it also updates `AGENTS.md` and `.claude/settings.json` while you haven't edited them, and otherwise keeps them and shows how to compare (`--take agents-md` or `--take settings` replaces one). It says which files it changed, and asks for Codex's re-trust only when the hooks did. It prints the commit of those files alone (`git add -A -- … && git commit -m 'cudl: upgrade' -- …`), so a draft, a running session's log, a moved pin or a code repo's staged change stays out of it; none when they are as the lab last committed them.
- Releases are tagged (`vX.Y.Z`, changes in `CHANGELOG.md`). `cudl --version` says which cudl you run, `.cudl/cudl --version` which one a lab runs, with a hash of the build; `upgrade` says from which to which. A build between releases is `X.Y.Z+dev`, after the release it follows.
- `cudl add <repo> <url> -b lab --from main` gives a repo an integration branch of your own, started from upstream's, so merged features don't pile onto upstream `main`. `cudl push` skips a branch that has no push remote configured, so it never lands on upstream by default.
- `cudl split <repo> --path notes/` moves an existing repo's artifact history into the lab: each imported commit keeps its author, date and message and pins the code commit it came from, so `git log -p -- code/<repo>` shows what the code was for every note. The code repo is only read; `--exclude` leaves out a path under it (another line of work's notes); `--dry-run` reports commits, sizes and pins not yet pushed, also while the lab has uncommitted changes (a running session's new log), which the real run wants committed.
- `cudl clean-branch <repo> <branch>` writes `<branch>-clean`: the same history without the artifact paths, for a release or an upstream PR. The original branch and every published SHA stay as they are; a map of original to clean commits goes into the lab.

## Parallel features

- `cudl new <feat> -r <repos>` creates a lab worktree on branch `feat/<feat>`. Each listed repo's `code/<repo>` is a worktree of the shared submodule, so all features share one object store per repo. With commit signing on, it checks that signing works, and answers, before it makes anything.
- Repos a feature doesn't own are checked out read-only at the lab's pinned commit. `cudl take <repo>` gives one a feature branch. A repo main adds later comes in with `sync`, checked out the same way (`take` checks out one an older cudl's sync left empty, and names the syncs that bring one the feature's lab hasn't yet: a stacked feature's comes through its parent).
- Their pins follow main (or the parent): `sync` moves their checkouts before a lab merge is committed or stops on a conflict, `commit` moves a checkout a merge left behind rather than record it, `sync` replaces an older pin of main's that an earlier merge left on the branch, and `finish` refuses to put one back into main.
- A feature follows a base in each repo it owns: the integration branch, or another local branch given with `new --base <repo>=<branch>` (or `take --base`). A remote-tracking branch is refused, with the command that makes a local one; a feature recorded with one (older cudl took it) gets the repair from `sync` and `finish`.
- `cudl open <feat> [--agent claude|codex] [--prompt "…"]` starts an agent session for a feature in a tmux session of its own, `<lab>-<feat>`, detached, so it takes over no terminal (an agent can open one for you mid-conversation), and says how to get there; `--prompt` gives the agent its first prompt. Run inside tmux, it gives the new session the environment the current session has (an SSH agent that is still there), as a window had. It leaves a tmux session of that name that is already there, says so when the new one ends at once (an agent not on tmux's `PATH`), and doesn't start the first tmux server from an agent's shell, which would keep that shell's environment for every tmux session after it. `--print` gives the command, to run yourself.
- `cudl ls` and `cudl status` show every feature at both levels: branches, ahead/behind, uncommitted changes, code commits the lab hasn't recorded, and the last session.
- A status page, if you want one: `cudl status set [-f <feat>] <section> "<text>"` writes that worktree's part (Running, Waiting on you, Next, Open, Recently done, or any other section) as its own file under the main lab's `status/`, committed on main at once, and cudl writes `STATUS.md` at the main lab's top from all of them, with each feature's code and last session and the sessions running. Sessions write only their own worktree's part, through cudl under the lab's lock, so none loses another's; the page itself is never committed (git ignores it) and is written again after each command that changes what it shows (`cudl status page` after plain git). A finished feature's part shrinks to a line; a `STATUS.md` cudl didn't write is never replaced.
- `cudl sync` merges the integration branches and the main lab into a feature. It merges rather than rebases, so pinned commits stay reachable. With commit signing on, it checks that signing works (the lab's, and a code repo's that signs another way) before it writes anything, and a lab merge git won't start (an untracked file where main has one) stops it with git's reason, before anything of that merge is written. It rehearses its code merges first (`git merge-tree`): one that would conflict after another went through, or an untracked file where the lab merge adds one, refuses before anything moves and names the files; the first merge to conflict with nothing before it, and the lab merge (the last), stop in place to be resolved there, as always.
- `cudl sync --lab-only` takes only the lab's side of what the feature follows (an upgrade, notes; the checkouts of repos it doesn't own follow, as in any sync) and leaves the code branches it owns as they are, saying what it didn't merge; the rest, a parent's re-pointing included, waits for a full sync. `cudl upgrade` suggests it for the features made before.
- `journal.md`, which a feature and main both append to, doesn't stop a sync's or a finish's lab merge: both sides' entries are kept (git's union merge). Labs made from now say so in their `.gitattributes` (`journal.md merge=union`), so merges by hand do the same; in an older lab, cudl's sync and finish do it themselves, with a note to look where the two meet.
- `cudl finish <feat>` fast-forwards the code branches, merges the lab branch, never leaves a detached HEAD, and removes the worktrees. It refuses and changes nothing when a feature isn't clean or up to date, or a session still works from it (its latest start ran there, or it moved in with EnterWorktree; one that only worked there with `-f` gets a note), and if it stops half-way (a hook, signing), rerunning it picks up where it stopped. A lab merge that conflicts only on the pin of a repo the feature owns, whose feature side already holds main's, doesn't stop it: its code merge records that pin.
- `cudl finish <feat> --keep` merges and leaves the worktree where it is. A session that goes on there writes its log in the kept worktree; at its end, main's copy (the one the finish merged) gets the same text, committed in main, as long as nobody changed main's copy since.
- `cudl finish --abandon` removes the worktrees but keeps the branches as `abandoned/<feat>-<time>`, waiting, as `finish` does, for a session that still works from it unless `--force`; rerun after a stop, it goes on where it stopped.
- Both keep the feature's ignored lab files (`scratch/`, `journal/raw/`), and what's untracked or ignored under `code/` beside the repos, in the main lab's `scratch/<feat>-<time>/`: removing a worktree would delete them.

## Rewrites and stacked features

- Every code commit the lab's history pins is kept (`refs/cudl/keep/<sha>`), so squashing, rebasing or amending a feature branch never breaks old lab commits; `cudl keep --check` audits it.
- `cudl squash` folds a feature's commits into one; it refuses commits already on any remote.
- `cudl new <child> --from <feature>` stacks a feature on an unfinished one: its plans, notes, handoff and code branches. `sync` follows the parent, and once the parent is finished, wherever the parent was merged. A repo main added after the parent was made comes in once the parent and then the child sync.
- When the parent was rewritten (squashed, amended), `sync` stops and `cudl sync --rebase` moves the child's own commits onto it. It refuses published commits without `--force` and merges that a rebase would lose, and a rebase finished by hand is recognised.
- When the lab commits a feature follows were made again with the same content (re-signed), `sync` puts the feature's own lab commits on the new copies, every file and merge as it was; `finish` refuses a feature that still holds the old ones.
- `cudl reparent -f <feature> <parent>` stacks a feature on another live feature (`main`: none), when its code had to build there instead: it rewrites what cudl records (the parent, each repo's base and the parent commit it holds), and says what follows: what the new parent has that it doesn't yet, what of the old parent it still holds (a finish merges that along), the old parent's lab history it carries. The next `sync` takes the new parent in. `--base <repo>=<feature>` moves one repo's code only: the lab keeps following its parent's notes while the code builds on another feature (reparent there before finishing). Files from a feature can also be taken once, as files: `git -C wt/<f> checkout feat/<other> -- <paths>`, then `cudl commit`.
- `cudl finish --stack <top>` finishes a whole stack bottom-up, syncing each level first. It checks every level before it starts and is resumable after a stop. It takes no `--keep`, and says what does: `cudl finish <bottom> --keep`, then `cudl finish --stack <top>`.

## Working the way you already do

- Plain git works in the lab and in `code/*`: lab git hooks keep every pinned commit, and the session-end hook records code commits nobody pinned yet.
- One session can work across features: `cudl <command> -f <feature>` from anywhere (`-f` after the command: the form the agents' permission rules allow); the session gets a linked log in each feature where it changes something through cudl, or resumes, and `/wrap` covers them all.
- `cudl feedback "…"` records a note about cudl as its own file in the main lab; nothing is sent. `cudl feedback --link <entry>` prints, for you to use by hand once the entry is free of private details, a search of cudl's issues and a new issue pre-filled with it. Agents are told never to open these links or post issues. An entry whose commit fails (signing, say) is taken out again, so the rerun records it once.
- `cudl push --feature <f> [--remote fork]` pushes a feature's code branches; pushes are branches only, never tags.

## Committing at both levels

- `cudl commit` commits every code repo with changes, then the lab with the new code pointers.
- One message for all, or separate ones with `-m <repo>=…` and `-m lab=…`.
- It checks everything before committing anything: read-only repos, wrong branches, rebases in progress, conflicts.
- If a commit fails partway, rerunning picks up where it stopped.
- Memory written from a feature is committed on the main lab, in a commit that names the session that committed it. A memory file that another session, still running, wrote and this one didn't is left for that session's own commit or end, by a session's commit or end anywhere. Its transcript shows the write: a file tool, a patch, or a shell command that writes the file (a redirect into it, `tee`, `sed -i`, `perl -i`, `cp`/`mv` onto it, `mv` or `rm` of it, Python's `open(…, 'w')` or `write_text`, also through a variable), not one that only reads it; its Claude Code subagents' and the sessions it started (a Codex it ran) count as its own. `memory/MEMORY.md` waits with a file it links that the commit doesn't hold, or leaves for another session, so the committed index never points at a missing file or describes an uncommitted version of one. Your own commit, from a shell, takes everything.
- A session's whole `cudl commit` takes its own session logs, its subagents' and those of sessions that ended (whose ends couldn't commit them), and leaves every other session's changed log (saying whose) for that session's own commit or end; your own commit, from a shell, takes all. The committed index lists exactly the logs the commit holds.
- What's untracked under `code/` (a build link, say) is never committed: `code/` holds only the code repos. It doesn't stop a sync or a finish, and a finish keeps it in `scratch/`.
- Trailers (a session link, say) reach the lab commits cudl makes for you: `--trailer "<Token>: <value>"` on `commit`, `sync`, `finish`, `new`, `squash`, `status`, `feedback`, `add` and `split` ends every lab commit the command makes with it, and no code commit. `commit` also gives the trailers of the lab's message (those with a hyphen in the token, like `Claude-Session:`) to the other lab commits it makes (the memory on main). A finish that stopped names its rerun with the trailers it was given.

## Sessions and journal

- One log per session in `journal/sessions/`, with the agent's summary on top and done, learned and dead-end sections below.
- `journal/INDEX.md` is generated from the logs and rebuilt after merges, so it never conflicts.
- `journal.md` holds curated findings; `handoff/<feature>.md` is a one-page state per feature.
- **Small starting context:** a session starts with only the handoff, the last 10 index entries and where things stand.
- **Hooks:**
  - session start creates the log and shows what cudl did since the last start where nobody saw it (a worktree removed or kept at an exit);
  - session end records commits, touched files and the transcript path (found by the session's id if it moved), then commits the session's logs, wherever they are, with the memory and plans the session wrote (a session that never got going, like a `claude -p` that failed on its arguments or a session closed before its first prompt, leaves no log, whatever was left uncommitted before it started);
  - session end gives the memory index a line for any memory file it doesn't list (two sessions writing the index at once can lose one).
  - a session's end counts its compactions in its transcript; the `wrap` skill asks to be used when the context is getting long.
  - a session whose end couldn't commit its log (a commit that failed on signing, say) leaves it with `ended:`; `sync` and `finish` commit it, as the end would have, instead of stopping. They commit the linked log of a session working in the feature from elsewhere as it is too; what still stops them names the session whose log it is.
  - in a feature, the start context gives the lab's paths absolute, and the line shown to you gives them from the main lab (`wt/<feature>/…`): a bare `journal/…` would read as the main lab's.
  - with a Go module in a code checkout, the start context says that Go stamps builds there with the lab's commit (it finds a repository only by a `.git` directory), and how to build without it.
- A `/wrap` skill fills in the log, rewrites the handoff and commits; it also moves into the lab the
  scripts whose output the session's notes cite, out of a scratchpad a reboot empties (`AGENTS.md`:
  such a script is committed beside the note that cites it).
- A log whose session ended without a wrap (`needs_summary: yes`) gets its prose from the `summarize` skill: `cudl summarize` lists them, and `cudl summarize <log>` prints a session's material from its transcript (the facts, the first prompt, the last compaction summary, the closing messages, each cut to a budget), for the agent to write from. The session start mentions those over a day old.
- `cudl import-sessions <paths>` indexes older Claude Code and Codex sessions as legacy entries. It finds them by recorded working directory, worktrees included, less a directory given with `--exclude` (another line of work's worktree); it's idempotent and handles ids that share a prefix.

## Upstream PRs

- `cudl pr link [-f <feat>] <repo> <url> [--push <remote>/<branch>] [--text <lab file>]` records a feature's pull request (one file per worktree, `.cudl/prs/<feature>.json`, committed, kept in main after the finish); `--remove` takes it out.
- `cudl pr status` reads each linked PR from GitHub with `gh` (GET requests only): its state, each reviewer's latest review, the comments since this clone last checked, the head's checks (failing ones also looked up on the base branch), whether the local branch is the PR's head, ahead or behind, and whether the integration branches hold it ("unknown" when the head isn't fetched). In main it covers every worktree's links, finished features' too.
- `cudl private <feat>` marks private work (a security fix under triage): `finish` and `push --feature` refuse it and every feature stacked on it until `cudl private <feat> --off`. The mark is the clone's git config, not the lab's.
- `cudl push` refuses to publish commits that say an agent wrote them (a `<Word>-Session:` trailer, a Co-Authored-By naming an agent, a session link, Claude Code's "Generated with" line), dry run included, judged on the commits no remote-tracking branch has; `push --feature` also checks the linked PR texts.

## Agents

- **Claude Code:**
  - shared memory via `autoMemoryDirectory`, and plans in each worktree's own `plans/`;
  - hooks for session start and session end;
  - Claude's own worktree command creates cudl features; "Remove worktree" on leaving `claude -w` commits what the session left onto the feature's branches and abandons it (branches kept). Whatever stops that (another session still there, a rebase in progress, a checkout on another branch) keeps the worktree, and the next session start says why.
- **Codex:**
  - `AGENTS.md` instructions, shared with Claude through `CLAUDE.md` = `@AGENTS.md`;
  - skills in `.agents/skills/`, symlinked into `.claude/skills/` for Claude;
  - the same hooks via `.codex/hooks.json`;
  - its session context includes the memory index.
- Session logs record which agent ran them.
- `AGENTS.md` tells the agent to build in a feature (proposing `cudl new` from the main lab) and to write findings down when they're settled, not only at `/wrap`. `cudl upgrade` keeps it in step with the template while you haven't edited it; once you have, it keeps yours and tells you how to compare.
- Agents started by agents: Codex run from a Claude session (a review through a skill, say) is logged as that session's subagent, with its prompt; it gets a short context telling it not to commit or wrap, commits nothing itself, and is listed under its parent in the index.
- Skills: `commit`, `feature` (you start it, not the agent), `wrap`, plus a user-level `cudl` bootstrap skill for wrapping or migrating a repo.

## Safety

- The agent never pushes: `cudl push` is a dry run unless given `--yes`, and `cudl finish` is left for you to run.
- Hooks never break a session.
- A code repo under development is not trusted for more than its code. Claude's hooks find the lab's `cudl` from the directory the session started in, not wherever the agent went; a repo's own `.cudl.json` doesn't make it a lab; a repo that ships a `.cudl` gets a warning at session start, since inside it `.cudl/cudl` is the repo's file.
- What an agent passes is checked before cudl uses it as a path: `-f` takes only a feature name, `new --handoff-from` a feature or a file inside the lab, and a session id has to be fit for a file name. `import-sessions` skips transcripts whose ids aren't, and names logs by the day only. The memory index doesn't read through links, and the lab's git hooks quote its path.
- `cudl install` puts `cudl` on your PATH and installs the bootstrap skill for both agents.
- Developing cudl in a lab: the copy in a feature's `code/` doesn't act on that lab (its `.cudl/cudl` does); try it in a scratch lab.
- End-to-end tests run on real git repos.
