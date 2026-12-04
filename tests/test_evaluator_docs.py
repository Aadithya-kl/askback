"""The evaluator reference keeps up with the evaluators, and its links go somewhere.

`docs/evaluators.md` is where a reader learns what a check needs and what it cannot see. An
evaluator added without a row there ships with neither said, and a relative link that moved
sends the reader nowhere.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import askback.evaluation  # noqa: F401  (importing registers the shipped evaluators)
from askback.core.registry import EVALUATORS

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
# Test modules and examples register their own; only the framework's belong in the reference.
SHIPPED = sorted(
    name for name in EVALUATORS.names() if EVALUATORS.get(name).__module__.startswith("askback.")
)


def _anchors(text: str) -> set[str]:
    """Heading anchors as GitHub makes them, for the headings these documents use."""
    prose = re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)
    headings = re.findall(r"^#{1,6} +(.+?) *$", prose, flags=re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


def test_there_are_shipped_evaluators_to_check() -> None:
    assert {"rule_based", "safety", "citation_existence"} <= set(SHIPPED)


@pytest.mark.parametrize("name", SHIPPED)
def test_every_shipped_evaluator_has_a_row(name: str) -> None:
    text = (DOCS / "evaluators.md").read_text(encoding="utf-8")
    assert re.search(rf"^\| `{name}` \|", text, flags=re.M), f"no table row for {name}"


@pytest.mark.parametrize("doc", ["evaluators.md", "reports.md"])
def test_its_relative_links_resolve(doc: str) -> None:
    text = (DOCS / doc).read_text(encoding="utf-8")
    links = [t for t in re.findall(r"\]\(([^)\s]+)\)", text) if "://" not in t]
    assert links, "no relative link found, so nothing was checked"
    for link in links:
        path, _, anchor = link.partition("#")
        target = (DOCS / path) if path else (DOCS / doc)
        assert target.exists(), link
        if anchor:
            assert anchor in _anchors(target.read_text(encoding="utf-8")), link
