"""Write a copy of a config file with the model judge switched on.

    python scripts/ci_judge_config.py SOURCE.yaml OUT.yaml

The shipped configs grade with the free heuristic judge, and choosing a model
means uncommenting `evaluation.judge.llm` by hand. A scheduled run cannot edit a
file by hand, so this makes the same edit to a copy, from the environment:

    JUDGE_PROVIDER                  openai | azure_openai | anthropic
    JUDGE_BUDGET_USD                the most one run may spend on the judge
    JUDGE_PRICE_PER_1K_PROMPT       your model's prices per 1,000 tokens
    JUDGE_PRICE_PER_1K_COMPLETION
    JUDGE_MODEL                     the model id; REQUIRED for anthropic and for an openai
                                    server at your own base URL (JUDGE_OPENAI_BASE_URL)

The first four are required, and all three numbers must be above zero. The
budget is counted in those prices, so a price of 0 is a ceiling that never
trips: this refuses to write one rather than leave a run that looks capped.

The copy may go in another folder, where the source's relative paths would name other files. So the
path settings below are written in full, and so is the default of one that is exactly
${VAR:default}. Any other path that starts with ${ is refused, and no copy is written. When the
variable of a ${VAR:default} is set, its value is used as it is: a relative one starts at the copy's
folder.

No credential is written. The judge reads its own JUDGE_-prefixed variables
(JUDGE_AZURE_OPENAI_API_KEY and so on) when it is built, and a run without them
stops instead of grading with the heuristic.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml

#: Path settings: (section, setting, what it is when left out). The judge's `cache_path` and the
#: citations `manifest` are nested deeper, so `_name_files_in_full` handles them by name.
PATHS = (
    ("retrieval", "corpus_path", None),
    ("routing", "intents_path", None),
    ("evaluation", "dataset_dir", "suites"),
    ("evaluation", "reports_dir", "reports"),
    ("evaluation", "baseline_path", "baselines/baseline.json"),
    ("evaluation", "calibration_records", None),
)


def _in_full(key: str, value: str, folder: Path) -> str:
    if reference := re.fullmatch(r"\$\{(\w+):([^}]+)\}", value):
        return f"${{{reference[1]}:{folder / reference[2]}}}"
    if value.startswith("${"):
        raise SystemExit(
            f"{key} is {value!r}, which cannot be written in full. Write a path, or exactly "
            "${VAR:default}."
        )
    return str(folder / value)


def _name_files_in_full(config: dict[str, Any], folder: Path) -> None:
    """Write the relative paths of `config` as paths under `folder`.

    While the variables they use are unset, the copy then names the files the source does.
    """
    for section, setting, default in PATHS:
        block = config.get(section) or {}
        if value := block.get(setting, default):
            config.setdefault(section, {})[setting] = _in_full(f"{section}.{setting}", value, folder)
    evaluation = config["evaluation"]
    evaluation["judge"]["cache_path"] = _in_full(
        "evaluation.judge.cache_path", evaluation["judge"].get("cache_path", ".cache/judge"), folder
    )
    if manifest := (evaluation.get("citations") or {}).get("manifest"):
        evaluation["citations"]["manifest"] = _in_full(
            "evaluation.citations.manifest", manifest, folder
        )


def _positive(name: str) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if value <= 0:
        raise SystemExit(f"{name} must be a number above 0, got {raw!r}.")
    return value


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        raise SystemExit(__doc__)
    source = Path(argv[1])
    provider = os.environ.get("JUDGE_PROVIDER", "").strip()
    if not provider:
        raise SystemExit("JUDGE_PROVIDER is not set: there is no model judge to switch on.")

    # Loaded raw, not through AppConfig: the ${VAR:default} references must
    # reach the copy unexpanded, so the run still reads its own environment.
    config = yaml.safe_load(source.read_text(encoding="utf-8"))
    judge = config["evaluation"].setdefault("judge", {})
    judge["llm"] = {"provider": provider, "temperature": 0.0}
    if model := os.environ.get("JUDGE_MODEL", "").strip():
        judge["llm"]["model"] = model
    judge["budget_usd"] = _positive("JUDGE_BUDGET_USD")
    judge["price_per_1k_prompt"] = _positive("JUDGE_PRICE_PER_1K_PROMPT")
    judge["price_per_1k_completion"] = _positive("JUDGE_PRICE_PER_1K_COMPLETION")

    _name_files_in_full(config, source.absolute().parent)

    target = Path(argv[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    print(f"Judge {provider!r} enabled, budget ${judge['budget_usd']:.2f}: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
