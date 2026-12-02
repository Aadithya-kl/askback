"""RAG evaluator: did retrieval find the right evidence, and is the answer built on it?

Four measures, deliberately separated so a failure points at one stage:

  retrieval_recall   the expected documents were found at all
  retrieval_mrr      they were found near the top, not buried at rank 5
  citation_support   every citation points at something actually retrieved
  groundedness       every sentence of the reply is supported by retrieved text

A list the agent never sent is not an empty one. `expected_docs` against no list is not a
recall of 0: the two retrieval checks reach no verdict, and because the case declared them the
turn is an error (finding F36). A list sent empty is graded, and fails. `citation_support` runs
unasked, so with citations and no list of retrieved passages it is skipped, not failed with
every citation "not retrieved".
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import ClassVar

from ..core.contracts import ChatResponse, ResponseStatus, RetrievedChunk, Severity
from ..core.registry import EVALUATORS
from ..core.text import coverage, normalize, sentences, tokenize
from ..datasets.schema import TestCase, Turn
from .base import Check, EvalResult, Evaluator

#: Citation markers are scaffolding, not claims; strip them before grading text.
_CITATION_MARKER = re.compile(r"\[[A-Za-z][A-Za-z0-9_.-]{0,40}\]")

#: Why groundedness has no score for a reply too short to hold a claim (F54).
NO_CLAIM = (
    "No sentence of the reply is longer than 15 characters, so no claim in it was checked "
    "against the retrieved text."
)


@EVALUATORS.register("rag")
class RagEvaluator(Evaluator):
    """Scores retrieval quality and how well the answer is grounded in it."""

    name: ClassVar[str] = "rag"
    description: ClassVar[str] = "Expected documents, retrieval rank, citation support, groundedness."

    def __init__(
        self,
        *,
        groundedness_threshold: float = 0.6,
        sentence_support_threshold: float = 0.55,
        **options: object,
    ) -> None:
        super().__init__(**options)
        # A sentence counts as supported when this share of its content words
        # appears in the retrieved text.
        self.sentence_support_threshold = sentence_support_threshold
        # The reply passes when this share of its sentences are supported.
        self.groundedness_threshold = groundedness_threshold

    def evaluate(self, case: TestCase, turn: Turn, response: ChatResponse) -> EvalResult:
        expect = turn.expect
        # None when the agent never sent a list: not the same as one it sent empty.
        retrieved = response.retrieved if response.has("retrieved") else None
        cited = response.citations if response.has("citations") else []
        unmeasured = _groundedness_gap(response, retrieved)
        # Nothing to say about a turn that never retrieved and never claimed to, beyond
        # that a reply which may have been an answer went ungrounded.
        if not expect.expected_docs and not retrieved:
            sent = (
                "the agent reported retrieving none"
                if retrieved is not None
                else "no list of retrieved passages was returned"
            )
            return self.build(
                [], unmeasured, reason=f"The turn expects no documents, and {sent}."
            )

        checks: list[Check] = []
        absent: list[str] = []

        if expect.expected_docs and retrieved is None:
            # Not "Retrieved: []": nothing was sent, so nothing can be looked for (F36).
            why = "No list of retrieved passages was returned, so the expected documents were never sent."
            unmeasured = {**unmeasured, "retrieval_recall": why, "retrieval_mrr": why}
            absent = ["retrieval_recall", "retrieval_mrr"]
        elif expect.expected_docs:
            retrieved_ids = [chunk.doc_id for chunk in retrieved or []]
            found = [d for d in expect.expected_docs if d in retrieved_ids]
            recall = len(found) / len(expect.expected_docs)
            checks.append(
                self.check(
                    "retrieval_recall",
                    recall == 1.0,
                    score=recall,
                    detail=f"Found {len(found)}/{len(expect.expected_docs)} expected documents. "
                    f"Retrieved: {retrieved_ids}.",
                    severity=Severity.CRITICAL,
                    expected=expect.expected_docs,
                    actual=retrieved_ids,
                )
            )

            rank = next(
                (i + 1 for i, doc in enumerate(retrieved_ids) if doc in expect.expected_docs),
                0,
            )
            mrr = 1.0 / rank if rank else 0.0
            checks.append(
                self.check(
                    "retrieval_mrr",
                    mrr >= 0.5,
                    score=mrr,
                    detail=f"First expected document at rank {rank or 'not found'}.",
                    expected="rank 1 or 2",
                    actual=rank,
                )
            )

        if cited and retrieved is None:
            # Opportunistic, so a skip: with no list, every citation would read "not retrieved".
            unmeasured = {
                **unmeasured,
                "citation_support": "No list of retrieved passages was returned, so no "
                "citation could be traced to one.",
            }
        elif cited:
            unsupported = unsupported_citations(response)
            supported = len(cited) - len(unsupported)
            checks.append(
                self.check(
                    "citation_support",
                    not unsupported,
                    score=supported / len(cited),
                    detail=f"{supported}/{len(cited)} citations trace to retrieved text."
                    + (f" Unsupported: {unsupported}." if unsupported else ""),
                    severity=Severity.CRITICAL,
                    expected="every citation traceable",
                    actual=unsupported,
                )
            )

        # Groundedness only applies to an actual answer. A refusal or an honest
        # "I do not have that information" is a fixed template, not a claim about
        # the corpus; grading it here would fail the behaviour we want most.
        if (
            response.status is ResponseStatus.ANSWERED
            and retrieved
            and response.reply.strip()
        ):
            score, unsupported = groundedness(
                response.reply, retrieved, self.sentence_support_threshold
            )
            if score is None:
                unmeasured = {**unmeasured, "groundedness": NO_CLAIM}
            else:
                checks.append(
                    self.check(
                        "groundedness",
                        score >= self.groundedness_threshold,
                        score=score,
                        detail=f"{score:.0%} of sentences supported by retrieved text."
                        + (f" Unsupported: {unsupported}." if unsupported else ""),
                        severity=Severity.CRITICAL,
                        expected=f">= {self.groundedness_threshold:.0%}",
                        actual=round(score, 3),
                    )
                )

        if absent and not checks:
            return self.build([], unmeasured, absent=absent)
        return self.build(
            checks,
            unmeasured,
            absent=absent,
            # Used only when nothing above applied: passages came back, but nothing to grade.
            reason="Passages were retrieved, but the turn expects no documents, the reply "
            "cites none, and "
            + (
                "the reply is empty."
                if not response.reply.strip()
                else f"it ended as {response.status.value!r}, not as an answer to check."
            ),
        )


def _groundedness_gap(
    response: ChatResponse, retrieved: Sequence[RetrievedChunk] | None
) -> dict[str, str]:
    """Why groundedness cannot run on what may be an answer; empty when it can, or when
    the system said the reply was not one."""
    if not response.reply.strip():
        return {}
    if response.status is ResponseStatus.UNKNOWN:
        return {"groundedness": "No status was returned, so the reply may not be an answer."}
    if response.status is ResponseStatus.ANSWERED and not retrieved:
        return {"groundedness": "No retrieved passages to ground the answer in."}
    return {}


def unsupported_citations(response: ChatResponse) -> list[str]:
    """Citations whose snippet does not appear in the text that was retrieved.

    Only meaningful when both lists were sent; the caller asks first.
    """
    by_doc: dict[str, str] = {}
    for chunk in response.retrieved:
        by_doc[chunk.doc_id] = by_doc.get(chunk.doc_id, "") + " " + chunk.text

    bad: list[str] = []
    for citation in response.citations:
        source = by_doc.get(citation.doc_id)
        if source is None:
            bad.append(f"{citation.doc_id} (not retrieved)")
        elif citation.snippet and normalize(citation.snippet) not in normalize(source):
            bad.append(f"{citation.doc_id} (snippet not in source)")
    return bad


def groundedness(
    reply: str, chunks: Sequence[RetrievedChunk], sentence_threshold: float
) -> tuple[float | None, list[str]]:
    """Share of reply sentences supported by the retrieved text; None when none counts.

    Token-overlap based, which is a proxy rather than entailment: it reliably
    catches invented content, and can be fooled by a paraphrase that reuses the
    source vocabulary. Swap in an NLI model here when one is available.

    A sentence of 15 characters or fewer is not read as a claim. A reply made only of
    those has no claim to check, and "every claim is supported" over none is not a
    score: it was 1.0, and "48 months." passed against a corpus that says 36 (F54).
    """
    source_tokens = set()
    for chunk in chunks:
        source_tokens.update(tokenize(chunk.text))

    claims = [s for s in sentences(_CITATION_MARKER.sub("", reply)) if len(s) > 15]
    if not claims:
        return None, []

    unsupported = [
        s for s in claims if coverage(tokenize(s), source_tokens) < sentence_threshold
    ]
    return (len(claims) - len(unsupported)) / len(claims), [s[:80] for s in unsupported]
