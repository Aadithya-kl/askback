# JUnit XML

```bash
askback --config askback.yaml eval --format json,junit --name run
# writes run.junit.xml beside run.json
```

It is redacted like every other report (`--redaction`, default `ci`). Not in the 0.1.0
release: until the next one, install from a clone.

## What each outcome means

| JUnit | askback |
|---|---|
| passed | the case passed, at least one check ran, and no critical check failed |
| `failure` | a critical check failed in any sample, a graded check failed in a case that did not pass, or the case did not pass for another measured reason |
| `error` | the case could not be run (agent unreachable, never converged), or the run is incomplete or empty |
| `skipped` | **not measured**: the case could not be judged, or no check ran |

## There are more tests than cases

A case can pass while some of its checks never ran, usually because the agent did not send
what they read. Each of those is listed as a `skipped` entry of its own:

```
refunds-1                                        passed
refunds-1 :: rag.groundedness (unmeasured)       skipped
refunds-1 :: llm_judge (judge degraded)          skipped
refunds-1 :: sample 2 (unmeasured)               skipped
```

`judge degraded` means a fallback graded the case because the judge you asked for failed.
The case keeps its verdict; the entry says the requested judge measured nothing.

Do not read the file's test count as the number of cases.

## A filtered run

With `--suite`, `--tag` or `--case`, the name of the file's root and of every `testsuite`
carries `[PARTIAL: ...]`, and so does the `askback.selection` property.

## Gate on the exit code, not on this file

Pass-rate gates, suite floors and the baseline comparison are decided by `askback eval` and
are **not** in the XML. A file with no failure in it can come from a run that exits `1`, `2`
or `3`. Keep the `askback eval` step's exit status as the thing that fails the job, and use
the XML to show where to look.

## Showing it in CI

Hand the file to your CI system's JUnit reader (in GitLab,
`artifacts: reports: junit:`; in Jenkins, the `junit` step). **GitHub Actions has no
built-in JUnit view** that we know of: it needs a third-party reporter action, which you
should pin to a commit SHA and give only the permissions it needs. This repository does not
use one yet, and the file has not been checked in any CI system's viewer.
