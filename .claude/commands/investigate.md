---
description: Answer a question about this repository without changing anything.
argument-hint: "<question>"
---

The question: $ARGUMENTS

Read only. No edits, no commits, no push, no branch switch, and no command that writes a file.

1. Note `git rev-parse HEAD` and `git status --porcelain`.
2. Read what the question needs.
3. Answer first, in a sentence or two. Then the evidence: every claim about the code has a
   `file:line`. Say which parts you checked by running something and which by reading.
4. Say what you looked for and did not find, and what you could not check. Not finding something is
   not proof that it is absent.
5. Run the two commands from step 1 again. If either changed, say so.

If the answer points to a fix, describe it and leave the code alone.
