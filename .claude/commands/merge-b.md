---
description: Put the current branch on main by fast-forward, then delete the branch.
disable-model-invocation: true
---

Do the steps in order. **Stop** at the first one that fails, and report it. Never force a push.

1. Run `pwd` and `git status -sb`. You must be on a named branch that is not `main`, with no
   uncommitted or untracked files. Remember the branch name.
2. `git fetch origin`, then `git rebase origin/main`. On a conflict: `git rebase --abort`, then
   **stop**. Code changed to settle a conflict has not been reviewed.
3. Run `scripts/gate.sh` as its own command, in the background, and wait for it. **Stop** unless it
   printed `PASSED:` and the sha of HEAD. (If it failed, leave the rebased branch as it is.)
4. `git push origin HEAD:main`, as its own command. If it is rejected because main moved, go back to
   step 2 once. If it is rejected again, **stop**.
5. `git fetch origin`, then `git merge-base --is-ancestor <branch> origin/main`. If that fails, the
   branch is not on main: **stop**, and delete nothing.
6. `git switch --detach origin/main`.
7. If `git ls-remote --heads origin <branch>` shows the branch:
   - The sha it prints is the branch head. Run `git merge-base --is-ancestor <branch head> origin/main`.
     Never delete the remote branch unless this succeeds, after the push in step 4. If it fails,
     **stop**, and delete nothing: the branch head is not on main. Expect this if step 2 rewrote
     commits that were already on origin.
   - If it succeeds, run `git push origin --delete <branch>`, as its own command.
8. `git branch -d <branch>`. Never `-D`.

Report: the sha now on main, the gate result with its HR counts, and what was deleted.
