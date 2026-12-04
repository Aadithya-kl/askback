# What a report carries

**Reports are redacted before they are written.** `ci` (default) replaces PII and credential
matches, cuts replies to 200 characters and withholds retrieved passages; `metrics_only` keeps
verdicts and scores and no text; `full` is for your own machine and is refused when `CI` is
set. `ci` does **not** promise that a 200-character excerpt is free of internal content: for
anything where the answer itself is sensitive, use `metrics_only`. An error about a reply that could not be read is logged, and a log has no
redaction mode, so it says what kind of body arrived and how large, never what it said. The JSON is canonical; HTML,
Excel, markdown, [JUnit XML](junit.md) and [SARIF](sarif.md) are rendered from it.
In this repository `reports/` is gitignored.

`--redaction` (or `evaluation.redaction`) picks the mode. The report that
[`evaluate`](api.md#evaluate) returns in memory is **not** redacted.
