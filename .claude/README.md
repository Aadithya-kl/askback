# .claude/

Working files for Claude Code in this repository. Committed on purpose: the plan and its
status are part of the repository's state, not someone's local notes.

| File | What it is |
|---|---|
| `PLAN.md` | the numbered execution plan, and its status. The file to pick up work from. |
| `commands/step.md` | `/step [id]` — execute one plan step: scope check, change, record, then as `/stage`. |
| `commands/stage.md` | `/stage <task>` — any task that is not a plan step: tests first, gate, review, push. |
| `commands/merge-b.md` | `/merge-b` — put the current branch on main by fast-forward, then delete it. |
| `commands/investigate.md` | `/investigate <question>` — read only; answers with `file:line`. |
| `commands/gate.md` | `/gate` — runs `scripts/gate.sh`, which holds the list of checks. |
| `commands/validate-agent.md` | `/validate-agent <agent>` — the Phase 1 loop, once per real agent. |
| `agents/reviewer.md` | reads the outgoing diff before a push. Only a clear verdict lets the push go on. |
| `hooks/push_guard.py` | refuses a push from Claude Code unless the gate passed on that commit. Wired in `settings.json`. |

`CLAUDE.md` in the repository root is the operating context and comes first in any session:
what the project is, the ten invariants, the architecture, the conventions. This directory is
*what to do next*; `CLAUDE.md` is *the rules while doing it*. On a conflict, `CLAUDE.md` wins
and the plan is wrong — say so rather than picking one.

## Known limits

- The push guard blocks some commands that only mention `git push`, such as a commit message in a
  heredoc, and any Bash command that names the gate's marker file. Use `git commit -F`.
- The reviewer was tested only on one-line faults: six planted faults and one clean change, once
  each. Nothing is known about how it does on a large diff.

`docs/ROADMAP.md` is the public version of `PLAN.md`: phases and reasoning, no step ids. Keep
them consistent. If a phase changes shape, both files change in the same commit.
