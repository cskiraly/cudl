---
name: summarize
description: Write the prose of session logs whose sessions ended without a wrap (`needs_summary: yes`) from what their transcripts show. Use when the session start says such logs are waiting, or when asked to summarize old sessions.
---

One session does this per worktree at a time.

1. `.cudl/cudl summarize` lists this worktree's logs whose session ended without a wrap (with
   `-f <feature>` for a feature; `--legacy` adds imported sessions).
2. For each, `.cudl/cudl summarize <log>` prints its material: the facts the hooks recorded, the first
   prompt, the last compaction summary, the agent's closing messages, each cut to a budget with where
   the rest is in the transcript. Read more of the transcript only where the material leaves the
   outcome unclear.
3. Read the log again just before you edit it: skip it unless it still has `needs_summary: yes` and
   `ended:`, and no `running_since:` (its session may be back). Keep any prose it has.
4. Fill in `goal:`, `outcome:` (`done`, `partial`, `abandoned`, or `unknown` when the material doesn't
   show it), `next:` and `tags:`, one line each, and under the headings about 20 lines at most: Done
   (with commit ids from the facts), Learned, Dead ends. Write only what the material shows. A linked
   log (`role: continued`) gets what the session did in that worktree, not its whole closing report.
   Then set `needs_summary: no`.
5. Leave the edited logs to your next commit or your wrap; don't commit them on their own.
