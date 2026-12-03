---
description: Run every gate CI runs, in CI's order, and report only what failed.
---

Run the gate as its own command, with nothing joined to it:

```bash
scripts/gate.sh
```

It takes more than five minutes. The list of checks is in the script and nowhere else. No code
changes in this command: if something fails, report it and stop.

On a clean tree, a pass records the commit that passed, and the hook in `.claude/settings.json`
refuses to push any other. `PASSED, NOT MARKED` means the checks passed on something that is not a
commit, so it cannot be pushed. It runs one Python version; CI runs five.

## What each result means

| | |
|---|---|
| `mypy src` not clean | a gate failure, not a style note. Strict, no exemption list, and do not start one. |
| a `pytest` skip under `--strict-env` | an error: a missing extra, not a passing test |
| `askback eval` red | a real regression in the framework or the bundled suite |
| HR example green, or fewer findings | **investigate before celebrating.** It is red on purpose; 80 of 101 pass, 1 is unmeasured and 28 critical checks fail. Fewer findings usually means a check stopped checking. |
| HR example findings changed at all | data. Report the count and which cases moved; do not restore the old number. |
| the wheel carries `askback_sim` | invariant 10 broken: the simulator must not ship |

## Report

Only what failed, with the command and the first useful line of output. If everything passed,
one line saying so plus the HR example's finding count, so a drift in it is visible over time.
