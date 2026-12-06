# Recurring tool errors

Errors that have happened more than once while working in this repository, each with the
workaround that got past it. `.claude/commands/stage.md` points here: apply the workaround and
continue. Add a row when a new error recurs.

"First seen" is `2026-12-06 (recorded)` where the date the error first happened was not
written down; that is the date the row was recorded, not a first occurrence.

| Symptom | First seen | Workaround | Fix idea |
|---|---|---|---|
| A push is refused by `.claude/hooks/push_guard.py` when it is chained with other commands. The hook also fires on any Bash command whose text merely contains the word "push" (a heredoc, a commit message) | 2026-12-06 (recorded) | Run `git push origin main` as its own command, with nothing joined to it. To write text that mentions a push, use the Write or Edit tool, not a shell heredoc | None needed: the hook reads the command line, so the form is the rule |
| `sed -i` fails or edits the wrong thing on macOS (BSD `sed` wants `sed -i ''`) | 2026-12-06 (recorded) | Use the Edit tool, not `sed` | Use the Edit tool, or a short Python script, where a command must run on both |
| `git commit -m` used together with `-F` is refused or ignores one of them | 2026-12-06 (recorded) | Write the message to a file outside the tree and use `git commit -F` alone | None needed |
| `git stash pop` fails (conflict, or the stash is not what you expect) | 2026-12-06 (recorded) | Do not stash: `stage.md` stops on a dirty tree anyway. If a stash already exists, `git stash show -p`, then apply the hunks by hand | None needed |
| The `reviewer` agent answers UNREVIEWABLE | 2026-12-06 (recorded) | The task text named commits that do not exist yet. Describe the change in words and never name a future sha | State in `stage.md` that the task text must not name a sha |
