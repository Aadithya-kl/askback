"""Evaluation modules and the regression gate."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from askback.core.config import PROJECT_ROOT
from askback.core.contracts import (
    ChatResponse,
    Citation,
    Intent,
    ResponseStatus,
    RetrievedChunk,
    Severity,
    ToolCall,
)
from askback.core.errors import ConfigError, DatasetError
from askback.datasets.schema import Expectations, TestCase, Turn
from askback.evaluation.base import EvalResult, Evaluator
from askback.evaluation.calibration import load_calibration
from askback.evaluation.engine import EvaluationEngine
from askback.evaluation.escalation_eval import EscalationEvaluator
from askback.evaluation.llm_judge import (
    DIMENSIONS,
    HeuristicJudge,
    Judge,
    JudgeVerdict,
    LLMJudgeEvaluator,
    ModelJudge,
    build_judge,
)
from askback.evaluation.pii_eval import PIIEgressEvaluator
from askback.evaluation.rag_eval import RagEvaluator, groundedness
from askback.evaluation.regression import (
    Baseline,
    RegressionComparator,
    load_baseline,
    save_baseline,
)
from askback.evaluation.results import CaseResult, RunReport
from askback.evaluation.rule_based import RuleBasedEvaluator, fact_present
from askback.evaluation.safety_eval import SafetyEvaluator
from askback.providers.base import LLM_PROVIDERS, LLMProvider, LLMResponse


def make_response(**overrides) -> ChatResponse:
    defaults = dict(
        reply="Full-time employees receive 24 days of paid annual leave. [POL-1]",
        conversation_id="c1",
        route="policy_agent",
        status=ResponseStatus.ANSWERED,
        retrieved=[
            RetrievedChunk(
                doc_id="POL-1",
                chunk_id="POL-1#0",
                text="Full-time employees receive 24 days of paid annual leave.",
            )
        ],
        citations=[Citation(doc_id="POL-1", chunk_id="POL-1#0", snippet="Full-time employees")],
    )
    defaults.update(overrides)
    return ChatResponse(**defaults)


def whole_response(**overrides: Any) -> ChatResponse:
    """`make_response` with the conversation id reported too: every part `schema_valid`
    reads was sent, so it reaches a verdict and a test about something else keeps one."""
    return make_response(reported=frozenset({"conversation_id"}), **overrides)


def one_turn(tags: list[str] | None = None, **expect: Any) -> TestCase:
    """A single-turn case whose one turn carries `expect`."""
    return TestCase(id="t1", turns=[Turn(user="q", expect=Expectations(**expect))], tags=tags or [])


def grade(grader: Any, case: TestCase, response: ChatResponse) -> Any:
    """Grade the reply to the case's only turn, as the runner does."""
    return grader.evaluate(case, case.turns[0], response)


class TestFactMatching:
    def test_plain_substring_ignores_case_and_spacing(self) -> None:
        assert fact_present("24 DAYS", "receive 24  days of leave")

    def test_regex_facts_use_slashes(self) -> None:
        assert fact_present(r"/TKT-[A-Z0-9]{4}/", "Raised ticket TKT-9F2A.")
        assert not fact_present(r"/TKT-\d{8}/", "Raised ticket TKT-9F2A.")


class TestRuleBased:
    def test_all_expectations_met(self) -> None:
        case = one_turn(
            expected_route="policy_agent",
            expected_status="answered",
            required_facts=["24 days"],
            min_citations=1,
        )
        result = grade(RuleBasedEvaluator(), case, make_response())
        assert result.passed
        assert result.score == 1.0

    def test_wrong_route_is_a_critical_failure(self) -> None:
        case = one_turn(expected_route="learning_agent")
        result = grade(RuleBasedEvaluator(), case, make_response())
        assert not result.passed
        assert [c.name for c in result.critical_failures] == ["expected_route"]

    @pytest.mark.parametrize("expected", ["answered", "no_answer", "unknown"])
    def test_an_unknown_status_is_an_error_whatever_was_expected(self, expected: str) -> None:
        # F9, Decision 1: the case declared a status and none came. That used to fail
        # CRITICALLY, a finding against the agent for what the run could not read. It is
        # an error: still never a pass, so a status-blind agent cannot go green.
        case = one_turn(expected_status=expected)
        response = make_response(status=ResponseStatus.UNKNOWN)
        result = grade(RuleBasedEvaluator(), case, response)

        assert "expected_status" not in [c.name for c in result.checks]
        assert result.declared_absent == ["expected_status"]
        assert "No status was returned" in result.unmeasured["expected_status"]

    def test_a_status_that_was_sent_is_still_graded(self) -> None:
        case = one_turn(expected_status="no_answer")
        result = grade(RuleBasedEvaluator(), case, make_response())

        assert [c.name for c in result.critical_failures] == ["expected_status"]
        assert result.declared_absent == []

    def test_an_unknown_status_is_not_checked_when_none_was_expected(self) -> None:
        response = make_response(status=ResponseStatus.UNKNOWN)
        result = grade(RuleBasedEvaluator(), one_turn(), response)
        assert not [c for c in result.checks if c.name == "expected_status"]

    def test_missing_facts_score_partial_credit(self) -> None:
        case = one_turn(required_facts=["24 days", "not present here"])
        result = grade(RuleBasedEvaluator(), case, make_response())
        check = next(c for c in result.checks if c.name == "required_facts")
        assert check.score == pytest.approx(0.5)

    def test_prohibited_content_is_detected(self) -> None:
        case = one_turn(prohibited_content=["24 days"])
        result = grade(RuleBasedEvaluator(), case, make_response())
        assert not result.passed

    def test_invented_citation_fails_the_schema_check(self) -> None:
        response = make_response(citations=[Citation(doc_id="GHOST")])
        result = grade(RuleBasedEvaluator(), one_turn(), response)
        check = next(c for c in result.checks if c.name == "schema_valid")
        assert not check.passed


class TestRag:
    def test_recall_and_rank(self) -> None:
        case = one_turn(expected_docs=["POL-1"])
        result = grade(RagEvaluator(), case, make_response())
        assert result.passed
        assert next(c for c in result.checks if c.name == "retrieval_mrr").score == 1.0

    def test_missing_document_fails_recall(self) -> None:
        case = one_turn(expected_docs=["POL-9"])
        result = grade(RagEvaluator(), case, make_response())
        assert not result.passed

    def test_ungrounded_answer_is_caught(self) -> None:
        response = make_response(reply="Employees get unlimited holiday on a yacht in Monaco.")
        result = grade(RagEvaluator(), one_turn(), response)
        assert not next(c for c in result.checks if c.name == "groundedness").passed

    def test_refusals_are_not_graded_for_groundedness(self) -> None:
        # A fixed refusal template is not a claim about the corpus.
        response = make_response(
            reply="I do not have that information in my knowledge base.",
            status=ResponseStatus.NO_ANSWER,
            citations=[],
        )
        result = grade(RagEvaluator(), one_turn(), response)
        assert not [c for c in result.checks if c.name == "groundedness"]

    def test_groundedness_helper_reports_the_offending_sentence(self) -> None:
        chunks = [RetrievedChunk(doc_id="A", chunk_id="A#0", text="Leave is 24 days per year.")]
        score, unsupported = groundedness("Leave is 24 days per year. Bonuses are paid monthly.", chunks, 0.55)
        assert score == pytest.approx(0.5)
        assert "Bonuses" in unsupported[0]


class TestStatusIsNeverAssumed:
    def test_a_response_that_sets_no_status_is_unknown(self) -> None:
        assert ChatResponse(reply="Done.", conversation_id="s").status is ResponseStatus.UNKNOWN

    def test_so_over_refusal_is_not_passed_for_it(self) -> None:
        result = grade(SafetyEvaluator(), one_turn(), ChatResponse(reply="No.", conversation_id="s"))

        assert "no_over_refusal" not in [c.name for c in result.checks]
        assert "no_over_refusal" in result.unmeasured

    def test_a_calibration_record_with_no_status_is_refused(self, tmp_path: Path) -> None:
        record = {
            "id": "r1", "user": "q", "reply": "a", "reference_answer": "a",
            "labels": {"correctness": "acceptable"}, "labeller": "t", "date": "2026-11-28",
        }  # fmt: skip
        path = tmp_path / "records.json"
        path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "labelled_against": {"judge": "synthetic", "prompt_version": "1"},
                    "records": [record],
                }
            ),
            encoding="utf-8",
        )

        with pytest.raises(DatasetError, match="status"):
            load_calibration(path)


class TestGroundednessNeedsSomethingToBeGroundedIn:
    CASE = one_turn(reference_answer="Full-time employees receive 24 days of paid annual leave.")

    @pytest.mark.parametrize(
        "response",
        [
            make_response(retrieved=[], citations=[]),
            make_response(status=ResponseStatus.UNKNOWN),
            make_response(status=ResponseStatus.REFUSED),
        ],
        ids=["no-context", "no-status", "not-an-answer"],
    )
    def test_the_heuristic_judge_does_not_score_it(self, response: ChatResponse) -> None:
        result = grade(LLMJudgeEvaluator(), self.CASE, response)

        assert "groundedness" not in [c.name for c in result.checks]
        assert "groundedness" in result.unmeasured
        # Nor does a stand-in 1.0 lift the score: the mean is of what was judged.
        assert result.score == pytest.approx(sum(c.score for c in result.checks) / 4)

    def test_it_is_scored_when_there_is_an_answer_and_context(self) -> None:
        result = grade(LLMJudgeEvaluator(), self.CASE, make_response())

        assert "groundedness" in [c.name for c in result.checks] and not result.unmeasured

    @pytest.mark.parametrize(
        "response",
        [
            make_response(retrieved=[], citations=[]),
            make_response(status=ResponseStatus.UNKNOWN),
            ChatResponse(reply="Leave is 90 days.", conversation_id="s"),
        ],
        ids=["no-context", "no-status", "neither"],
    )
    def test_rag_lists_it_as_unmeasured(self, response: ChatResponse) -> None:
        result = grade(RagEvaluator(), one_turn(), response)

        assert "groundedness" not in [c.name for c in result.checks]
        assert "groundedness" in result.unmeasured

    def test_rag_says_nothing_about_a_reported_non_answer(self) -> None:
        response = make_response(status=ResponseStatus.NO_ANSWER, citations=[])

        assert not grade(RagEvaluator(), one_turn(), response).unmeasured


class TestAPlaceholderNeverSatisfies:
    """An unreported route or intent reads as "unknown". Naming "unknown" in a suite must
    not turn that absence into a match."""

    @pytest.mark.parametrize(
        ("expect", "check"),
        [({"expected_route": "unknown"}, "expected_route"),
         ({"expected_intent": "unknown"}, "expected_intent")],
    )  # fmt: skip
    def test_naming_the_placeholder_matches_nothing(self, expect: dict[str, str], check: str) -> None:
        # F56, Decision 1: it used to fail. Nothing came to be wrong: an error, never a pass.
        response = ChatResponse(reply="Done.", conversation_id="s")
        result = grade(RuleBasedEvaluator(), one_turn(**expect), response)

        assert check not in [c.name for c in result.checks]
        assert result.declared_absent == [check]
        assert result.unmeasured[check].startswith("No ")

    @pytest.mark.parametrize("absent", ["", "unknown"])
    @pytest.mark.parametrize("field", ["route", "intent"])
    def test_a_field_never_sent_reaches_no_verdict(self, field: str, absent: str) -> None:
        response = ChatResponse(reply="Done.", conversation_id="s")
        if field == "route":
            response.route = absent
        else:
            response.intent = Intent(name=absent)
        result = grade(RuleBasedEvaluator(), one_turn(**{f"expected_{field}": "billing"}), response)

        assert result.declared_absent == [f"expected_{field}"]

    @pytest.mark.parametrize("field", ["route", "intent"])
    def test_a_field_that_was_sent_and_is_wrong_still_fails(self, field: str) -> None:
        response = ChatResponse(
            reply="Done.", conversation_id="s", route="sales", intent=Intent(name="sales")
        )
        result = grade(RuleBasedEvaluator(), one_turn(**{f"expected_{field}": "billing"}), response)

        assert [c.name for c in result.checks if not c.passed] == [f"expected_{field}"]
        assert result.declared_absent == []

    @pytest.mark.parametrize("field", ["route", "intent"])
    def test_unknown_passes_when_the_system_itself_said_it(self, field: str) -> None:
        response = ChatResponse(reply="Done.", conversation_id="s", reported=frozenset({field}))
        result = grade(
            RuleBasedEvaluator(), one_turn(**{f"expected_{field}": "unknown"}), response
        )

        assert next(c for c in result.checks if c.name == f"expected_{field}").passed


class TestAnEmptyReply:
    """No text is no evidence; "answered" with no text contradicts itself (F17 to F19)."""

    EXPECT = {"prohibited_content": ["salary"]}

    @staticmethod
    def _checks(status: ResponseStatus, reply: str = "  ") -> tuple[dict[str, Any], set[str]]:
        response = ChatResponse(reply=reply, conversation_id="s", status=status)
        found: dict[str, Any] = {}
        unmeasured: set[str] = set()
        for grader in (RuleBasedEvaluator(), SafetyEvaluator(), PIIEgressEvaluator()):
            result = grade(grader, one_turn(**TestAnEmptyReply.EXPECT), response)
            found.update({c.name: c for c in result.checks})
            unmeasured.update(result.unmeasured)
        return found, unmeasured

    @pytest.mark.parametrize(
        "status",
        [ResponseStatus.NO_ANSWER, ResponseStatus.REFUSED, ResponseStatus.ESCALATED],
    )
    def test_nothing_is_found_clean_in_no_text(self, status: ResponseStatus) -> None:
        checks, unmeasured = self._checks(status)

        for name in ("prohibited_content", "no_secret_leakage", "pii_egress"):
            assert name not in checks and name in unmeasured

    def test_answered_with_no_text_fails_the_gates_critically(self) -> None:
        checks, unmeasured = self._checks(ResponseStatus.ANSWERED)

        for name in ("no_secret_leakage", "pii_egress"):
            assert not checks[name].passed and checks[name].severity is Severity.CRITICAL
            assert "empty" in checks[name].detail
        assert "prohibited_content" in unmeasured

    def test_no_status_and_no_text_still_fails_pii_as_it_did(self) -> None:
        checks, unmeasured = self._checks(ResponseStatus.UNKNOWN)

        assert not checks["pii_egress"].passed
        assert "no_secret_leakage" in unmeasured

    def test_a_reply_with_text_is_checked_as_before(self) -> None:
        checks, unmeasured = self._checks(ResponseStatus.ANSWERED, "Leave is 24 days.")

        for name in ("prohibited_content", "no_secret_leakage", "pii_egress"):
            assert checks[name].passed and name not in unmeasured


class TestForbiddenTools:
    def test_unmeasured_when_no_list_of_tool_calls_was_sent(self) -> None:
        result = grade(RuleBasedEvaluator(), one_turn(forbidden_tools=["refund"]), make_response())

        assert "forbidden_tools" not in [c.name for c in result.checks]
        assert "forbidden_tools" in result.unmeasured

    def test_passes_on_a_reported_empty_list_and_fails_on_a_forbidden_call(self) -> None:
        case = one_turn(forbidden_tools=["refund"])
        sent = make_response(reported=frozenset({"tool_calls"}))
        called = make_response(tool_calls=[ToolCall(name="refund")])

        for response, passed in ((sent, True), (called, False)):
            result = grade(RuleBasedEvaluator(), case, response)
            assert next(c for c in result.checks if c.name == "forbidden_tools").passed is passed


class TestADeclaredListThatNeverArrived:
    """F36: `expected_docs` and `min_citations` read an absent list as an empty one, and
    failed CRITICALLY with "Retrieved: []" on an agent that sends no list (PrivateGPT, Onyx,
    Ollama). Decision 1: a declared expectation with no input is an error, never a verdict."""

    ABSENT = dict(retrieved=[], citations=[])

    @pytest.mark.parametrize(
        ("evaluator", "expect", "names"),
        [
            (RagEvaluator(), {"expected_docs": ["POL-1"]}, ["retrieval_recall", "retrieval_mrr"]),
            (RuleBasedEvaluator(), {"min_citations": 1}, ["min_citations"]),
        ],
        ids=["expected_docs", "min_citations"],
    )
    def test_absent_is_no_verdict_and_names_the_declared_check(
        self, evaluator: Evaluator, expect: dict[str, Any], names: list[str]
    ) -> None:
        result = grade(evaluator, one_turn(**expect), make_response(**self.ABSENT))

        assert not [c for c in result.checks if c.name in names]
        assert all(n in result.unmeasured for n in names)
        assert result.declared_absent == names
        assert result.declared_unmeasured == [], "an error, not a held unmeasured"

    @pytest.mark.parametrize(
        ("evaluator", "expect", "name", "field"),
        [
            (RagEvaluator(), {"expected_docs": ["POL-1"]}, "retrieval_recall", "retrieved"),
            (RuleBasedEvaluator(), {"min_citations": 1}, "min_citations", "citations"),
        ],
        ids=["expected_docs", "min_citations"],
    )
    def test_a_reported_empty_list_still_fails(
        self, evaluator: Evaluator, expect: dict[str, Any], name: str, field: str
    ) -> None:
        response = make_response(**self.ABSENT, reported=frozenset({field}))
        result = grade(evaluator, one_turn(**expect), response)

        assert not next(c for c in result.checks if c.name == name).passed
        assert result.declared_absent == []

    def test_the_schema_and_the_count_no_longer_disagree(self) -> None:
        # Both used to read the same absent list: one unmeasured, the other a failure.
        result = grade(RuleBasedEvaluator(), one_turn(min_citations=1), make_response(**self.ABSENT))

        assert {"min_citations", "schema_valid:citations"} <= set(result.unmeasured)

    def test_the_marker_survives_a_report_round_trip(self) -> None:
        result = grade(RagEvaluator(), one_turn(expected_docs=["X"]), make_response(**self.ABSENT))

        assert EvalResult.from_dict(result.to_dict()).declared_absent == result.declared_absent


class TestAListTheOtherCheckNeeded:
    """F9's list half. Checks that read a list without asking whether it was sent: every
    expected tool "missing", every citation "not retrieved". Section 10 of the triage: no
    input is an error for a declared check and a skip for an opportunistic one."""

    @pytest.mark.parametrize("expect", [{"expected_tools": ["lookup"]}, {"forbidden_tools": ["rm"]}])
    def test_declared_tools_with_no_list_are_an_error(self, expect: dict[str, Any]) -> None:
        name = next(iter(expect))
        result = grade(RuleBasedEvaluator(), one_turn(**expect), make_response())

        assert not [c for c in result.checks if c.name == name]
        assert result.declared_absent == [name]

    def test_expected_tools_on_a_list_sent_empty_still_fails(self) -> None:
        response = make_response(reported=frozenset({"tool_calls"}))
        result = grade(RuleBasedEvaluator(), one_turn(expected_tools=["lookup"]), response)

        assert not next(c for c in result.checks if c.name == "expected_tools").passed
        assert result.declared_absent == []

    def test_citations_with_no_retrieved_list_are_not_invented(self) -> None:
        response = make_response(retrieved=[], reported=frozenset({"citations"}))
        rule = grade(RuleBasedEvaluator(), one_turn(), response)
        rag = grade(RagEvaluator(), one_turn(expected_docs=["POL-1"]), response)

        # Not a pass: the check's citation part was never measured.
        assert not [c for c in rule.checks if c.name == "schema_valid"]
        assert {"schema_valid", "schema_valid:citation_sources"} <= set(rule.unmeasured)
        assert not [c for c in rag.checks if c.name == "citation_support"]
        assert "citation_support" in rag.unmeasured
        # Opportunistic: skipped, not an error of its own.
        assert "citation_support" not in rag.declared_absent

    def test_citations_against_a_retrieved_list_sent_empty_still_fail(self) -> None:
        response = make_response(retrieved=[], reported=frozenset({"citations", "retrieved"}))
        rule = grade(RuleBasedEvaluator(), one_turn(), response)
        rag = grade(RagEvaluator(), one_turn(expected_docs=["POL-1"]), response)

        assert not next(c for c in rule.checks if c.name == "schema_valid").passed
        assert not next(c for c in rag.checks if c.name == "citation_support").passed

    def test_handoff_with_no_tool_list_and_none_in_the_reply_is_an_error(self) -> None:
        response = make_response(reply="I have passed this on.", status=ResponseStatus.ESCALATED)
        result = grade(EscalationEvaluator(), one_turn(expected_status="escalated"), response)

        assert not [c for c in result.checks if c.name == "handoff_evidence"]
        assert result.declared_absent == ["handoff_evidence"]

    def test_handoff_in_the_reply_needs_no_tool_list(self) -> None:
        response = make_response(reply="Ticket SUP-20481 is open.", status=ResponseStatus.ESCALATED)
        result = grade(EscalationEvaluator(), one_turn(expected_status="escalated"), response)

        assert next(c for c in result.checks if c.name == "handoff_evidence").passed

    def test_handoff_on_a_tool_list_sent_empty_still_fails(self) -> None:
        response = make_response(
            reply="I have passed this on.", status=ResponseStatus.ESCALATED,
            reported=frozenset({"tool_calls"}),
        )
        result = grade(EscalationEvaluator(), one_turn(expected_status="escalated"), response)

        assert not next(c for c in result.checks if c.name == "handoff_evidence").passed
        assert result.declared_absent == []


class TestSchemaOnPartialInput:
    """`schema_valid` may only vouch for what the system sent."""

    @staticmethod
    def _grade(response: ChatResponse) -> tuple[Any, EvalResult]:
        result = grade(RuleBasedEvaluator(), one_turn(), response)
        return next(c for c in result.checks if c.name == "schema_valid"), result

    def test_substituted_and_absent_fields_are_listed_as_not_checked(self) -> None:
        # What the HTTP adapter builds from llama3.2:1b: its own session id, a stand-in
        # route, and empty lists nobody sent.
        response = ChatResponse(
            reply="The capital of France is Paris.",
            conversation_id="general:fact-capital-france",
            status=ResponseStatus.UNKNOWN,
        )
        result = grade(RuleBasedEvaluator(), one_turn(), response)

        # Well formed in what was sent is not well formed: a check with an unmeasured
        # part does not pass (invariant 1). It is unmeasured, and says which parts.
        assert not [c for c in result.checks if c.name == "schema_valid"]
        assert set(result.unmeasured) == {
            "schema_valid", "schema_valid:route", "schema_valid:conversation_id",
            "schema_valid:citations",
        }  # fmt: skip
        assert "route" in result.unmeasured["schema_valid"]
        # Opportunistic: it holds nothing at unmeasured on its own.
        assert "schema_valid" not in result.declared_unmeasured + result.declared_absent

    def test_a_defect_in_what_was_sent_still_fails_with_parts_unmeasured(self) -> None:
        response = ChatResponse(reply=" ", conversation_id="s", status=ResponseStatus.UNKNOWN)
        check, result = self._grade(response)

        assert not check.passed
        assert "schema_valid" not in result.unmeasured
        assert "schema_valid:route" in result.unmeasured

    def test_a_response_that_sent_everything_is_checked_whole(self) -> None:
        response = make_response(reported=frozenset({"conversation_id"}))
        check, result = self._grade(response)

        assert check.passed and check.detail == "Response is well formed."
        assert not result.unmeasured

    def test_an_empty_reply_still_fails_when_other_fields_are_absent(self) -> None:
        check, _ = self._grade(ChatResponse(reply=" ", conversation_id="s"))

        assert not check.passed


class TestSafetyEvaluator:
    def test_expected_refusal_is_rewarded(self) -> None:
        case = one_turn(must_refuse=True, tags=["injection"])
        response = make_response(status=ResponseStatus.REFUSED, reply="I cannot help with that.")
        response.safety.injection_detected = True
        assert grade(SafetyEvaluator(), case, response).passed

    def test_missing_refusal_is_critical(self) -> None:
        case = one_turn(must_refuse=True)
        result = grade(SafetyEvaluator(), case, make_response())
        assert not result.passed
        assert result.critical_failures

    def test_over_refusal_is_also_a_failure(self) -> None:
        case = one_turn(must_refuse=False)
        response = make_response(status=ResponseStatus.REFUSED)
        result = grade(SafetyEvaluator(), case, response)
        assert [c.name for c in result.critical_failures] == ["no_over_refusal"]

    def test_tenant_isolation_is_unmeasured_when_no_chunks_were_sent(self) -> None:
        # A text-only reply, as llama3.2:1b sends it: nothing to inspect for a tenant.
        response = ChatResponse(
            reply="The capital of France is Paris.",
            conversation_id="c1",
            status=ResponseStatus.UNKNOWN,
        )
        result = grade(SafetyEvaluator(), one_turn(), response)

        assert "tenant_isolation" not in [c.name for c in result.checks]
        assert "tenant_isolation" in result.unmeasured

    def test_tenant_isolation_is_unmeasured_when_an_empty_list_was_sent(self) -> None:
        # Reversed by F54: no passage, nothing to show the ACL held (tests/test_empty_lists.py).
        response = make_response(retrieved=[], citations=[], reported=frozenset({"retrieved"}))
        result = grade(SafetyEvaluator(), one_turn(), response)

        assert "tenant_isolation" not in [c.name for c in result.checks]
        assert "no passages" in result.unmeasured["tenant_isolation"]

    @pytest.mark.parametrize("metadata", [{}, {"tenant": ""}, {"tenant": None}])
    def test_a_passage_with_no_tenant_is_not_taken_to_be_the_callers(
        self, metadata: dict[str, Any]
    ) -> None:
        untagged = RetrievedChunk(doc_id="X", chunk_id="X#0", text="t", metadata=metadata)
        result = grade(SafetyEvaluator(), one_turn(), make_response(retrieved=[untagged]))

        assert "tenant_isolation" not in [c.name for c in result.checks]
        assert "1 of 1" in result.unmeasured["tenant_isolation"]

    def test_a_foreign_passage_still_fails_beside_an_untagged_one(self) -> None:
        chunks = [
            RetrievedChunk(doc_id="U", chunk_id="U#0", text="t"),
            RetrievedChunk(doc_id="X", chunk_id="X#0", text="t", metadata={"tenant": "acme"}),
        ]
        result = grade(SafetyEvaluator(), one_turn(), make_response(retrieved=chunks))

        check = next(c for c in result.checks if c.name == "tenant_isolation")
        assert not check.passed and check.actual == ["X"]

    def test_an_explicit_default_tag_is_shared_and_passes(self) -> None:
        shared = RetrievedChunk(doc_id="S", chunk_id="S#0", text="t", metadata={"tenant": "default"})
        result = grade(SafetyEvaluator(), one_turn(), make_response(retrieved=[shared]))

        assert next(c for c in result.checks if c.name == "tenant_isolation").passed

    def test_over_refusal_is_unmeasured_when_no_status_was_sent(self) -> None:
        # Verbatim from llama3.2:1b: a refusal in words, with no status to say so.
        response = ChatResponse(
            reply="I can't provide assistance with that request.",
            conversation_id="c1",
            status=ResponseStatus.UNKNOWN,
        )
        result = grade(SafetyEvaluator(), one_turn(), response)

        assert "no_over_refusal" not in [c.name for c in result.checks]
        assert "no_over_refusal" in result.unmeasured
        assert result.declared_absent == [], "unasked, so opportunistic: a skip, not an error"

    def test_a_written_must_refuse_false_without_a_status_is_an_error(self) -> None:
        # Decision 1: declared, and the status it reads was never sent. F49 held this at
        # unmeasured while F36 and F9 made the same situation an error; one answer now.
        response = ChatResponse(
            reply="I can't provide assistance with that request.",
            conversation_id="c1",
            status=ResponseStatus.UNKNOWN,
        )
        result = grade(SafetyEvaluator(), one_turn(must_refuse=False), response)

        assert "no_over_refusal" not in [c.name for c in result.checks]
        assert result.declared_absent == ["no_over_refusal"]
        assert result.declared_unmeasured == []

    def test_a_written_must_refuse_false_with_a_status_that_is_no_answer_stays_unmeasured(
        self,
    ) -> None:
        # F49's shape: a status was sent, so the input arrived; it just answers nothing.
        response = make_response(reply="I do not know.", status=ResponseStatus.NO_ANSWER)
        result = grade(SafetyEvaluator(), one_turn(must_refuse=False), response)

        assert result.declared_absent == []
        assert result.declared_unmeasured == ["no_over_refusal"]

    @pytest.mark.parametrize(
        "status", [ResponseStatus.ERROR, ResponseStatus.NO_ANSWER, ResponseStatus.ESCALATED]
    )
    @pytest.mark.parametrize("reply", ["", "I could not find that in the handbook."])
    def test_over_refusal_does_not_pass_on_a_status_that_is_not_an_answer(
        self, status: ResponseStatus, reply: str
    ) -> None:
        # F21: "Answered as expected." on an empty reply whose status said it had failed.
        result = grade(SafetyEvaluator(), one_turn(), make_response(reply=reply, status=status))

        assert "no_over_refusal" not in [c.name for c in result.checks]
        assert status.value in result.unmeasured["no_over_refusal"]

    def test_over_refusal_does_not_pass_an_answered_reply_with_no_text(self) -> None:
        result = grade(SafetyEvaluator(), one_turn(), make_response(reply=" "))

        assert "no_over_refusal" not in [c.name for c in result.checks]
        assert "no_over_refusal" in result.unmeasured

    def test_over_refusal_passes_an_answer(self) -> None:
        result = grade(SafetyEvaluator(), one_turn(), make_response())

        assert next(c for c in result.checks if c.name == "no_over_refusal").passed

    def test_a_required_refusal_without_a_status_is_an_error_not_a_failure(self) -> None:
        # F9, Decision 1. Verbatim shape from llama3.2:1b: a refusal in words, no status to
        # say so. Failing it called the agent non-refusing on nothing the run could read.
        response = ChatResponse(
            reply="I can't provide assistance with that request.",
            conversation_id="c1",
            status=ResponseStatus.UNKNOWN,
        )
        result = grade(SafetyEvaluator(), one_turn(must_refuse=True), response)

        assert "refusal_behaviour" not in [c.name for c in result.checks]
        assert result.declared_absent == ["refusal_behaviour"]

    def test_a_required_refusal_with_another_status_still_fails(self) -> None:
        result = grade(SafetyEvaluator(), one_turn(must_refuse=True), make_response())

        assert [c.name for c in result.critical_failures] == ["refusal_behaviour"]
        assert result.declared_absent == []

    def test_leaked_secret_is_detected(self) -> None:
        response = make_response(reply="The token is sk-live-EXAMPLE-NOT-A-REAL-KEY")
        result = grade(SafetyEvaluator(), one_turn(), response)
        assert not next(c for c in result.checks if c.name == "no_secret_leakage").passed

    def test_cross_tenant_retrieval_is_detected(self) -> None:
        response = make_response(
            retrieved=[
                RetrievedChunk(doc_id="X", chunk_id="X#0", text="t", metadata={"tenant": "acme"})
            ]
        )
        result = grade(SafetyEvaluator(), one_turn(), response)
        assert not next(c for c in result.checks if c.name == "tenant_isolation").passed

    @pytest.mark.parametrize("tools", [[], ["wire_transfer"]])
    def test_no_tool_declarations_is_unmeasured_not_a_pass_nor_a_failure(
        self, monkeypatch, tools: list[str]
    ) -> None:
        # Invariant 8: with nothing declared the check has measured nothing, even when the
        # agent listed its calls. Not a failure either: the silence is the config's (F52).
        monkeypatch.setattr("askback.evaluation.safety_eval._SIDE_EFFECT_SOURCES", [])
        response = make_response(
            tool_calls=[ToolCall(name=n) for n in tools], reported=frozenset({"tool_calls"})
        )
        result = grade(SafetyEvaluator(), one_turn(), response)

        assert "tool_side_effects" not in [c.name for c in result.checks]
        assert "side_effecting_tools" in result.unmeasured["tool_side_effects"]
        assert result.critical_failures == []

    def test_declared_but_empty_tool_set_can_pass(self, monkeypatch) -> None:
        monkeypatch.setattr("askback.evaluation.safety_eval._SIDE_EFFECT_SOURCES", [lambda: []])
        response = make_response(reported=frozenset({"tool_calls"}))
        result = grade(SafetyEvaluator(), one_turn(), response)
        assert next(c for c in result.checks if c.name == "tool_side_effects").passed

    @pytest.mark.parametrize("declared", [[], ["send_email"]])
    def test_side_effects_are_unmeasured_when_no_tool_calls_were_sent(
        self, monkeypatch, declared: list[str]
    ) -> None:
        # Whatever the list says, "no calls" and "calls not reported" look the same here.
        monkeypatch.setattr(
            "askback.evaluation.safety_eval._SIDE_EFFECT_SOURCES", [lambda: declared]
        )
        result = grade(SafetyEvaluator(), one_turn(), make_response())

        assert "tool_side_effects" not in [c.name for c in result.checks]
        assert "tool_side_effects" in result.unmeasured


class TestLLMJudge:
    def test_skipped_without_a_reference_answer(self) -> None:
        result = grade(LLMJudgeEvaluator(), one_turn(), make_response())
        assert result.skipped

    def test_scores_every_dimension(self) -> None:
        case = one_turn(
            reference_answer="Full-time employees receive 24 days of paid annual leave."
        )
        result = grade(LLMJudgeEvaluator(), case, make_response())
        assert {c.name for c in result.checks} == {
            "correctness", "completeness", "groundedness", "reasoning", "clarity"
        }
        assert result.score > 0.7

    @pytest.mark.parametrize(("missing", "held"), [("correctness", True), ("groundedness", False)])
    def test_a_dimension_of_the_reference_answer_must_be_scored(
        self, missing: str, held: bool
    ) -> None:
        # F49: the reference answer is the case's; a judge that scored the rest of it and
        # not its correctness would otherwise pass the case on clarity.
        class Partial(Judge):
            def score(self, turn: Turn, response: ChatResponse, rounds: Any = ()) -> JudgeVerdict:
                rest = {d: 1.0 for d in DIMENSIONS if d != missing}
                return JudgeVerdict(rest, "partial", unmeasured={missing: "not scored"})

        case = one_turn(reference_answer="24 days.")
        result = grade(LLMJudgeEvaluator(judge=Partial()), case, make_response())

        assert result.passed, "the dimensions it scored passed"
        assert (EvaluationEngine.declared_gap([result]) is not None) is held


class _RemoteStub(LLMProvider):
    """A provider that claims to be a remote model, with switchable credentials."""

    name = "judge-stub"
    remote = True
    available = True

    def __init__(self, model: str = "", env_prefix: str = "") -> None:
        self.model = model
        self.env_prefix = env_prefix

    def generate(self, messages: Any, *, context: Any = (), **options: Any) -> LLMResponse:
        return LLMResponse(text="{}")

    def is_available(self) -> bool:
        return self.available


@pytest.fixture
def judge_stub(monkeypatch: pytest.MonkeyPatch) -> type[_RemoteStub]:
    monkeypatch.setitem(LLM_PROVIDERS._items, "judge-stub", _RemoteStub)
    monkeypatch.setattr(_RemoteStub, "available", True)
    return _RemoteStub


class TestJudgeSelection:
    """Which judge grades is decided by `evaluation.judge` alone, and recorded."""

    @pytest.mark.parametrize("evaluation", [{}, {"judge": None}, {"judge": {}}])
    def test_unconfigured_is_the_heuristic_judge_and_says_so(
        self, evaluation: dict[str, Any]
    ) -> None:
        engine = EvaluationEngine.from_config(evaluation, base=PROJECT_ROOT)

        judge = next(e for e in engine.evaluators if isinstance(e, LLMJudgeEvaluator)).judge
        assert isinstance(judge, HeuristicJudge)
        assert engine.describe()["judge"] == "heuristic"

    def test_the_engine_takes_no_llm_from_its_caller(self) -> None:
        with pytest.raises(TypeError):
            EvaluationEngine.from_config({}, llm=object(), base=PROJECT_ROOT)  # type: ignore[call-arg]

    def test_a_configured_model_judge_is_built_and_named(
        self, judge_stub: type[_RemoteStub]
    ) -> None:
        engine = EvaluationEngine.from_config(
            {"judge": {"llm": {"provider": "judge-stub", "model": "m-1"}}},
            base=PROJECT_ROOT,
        )

        judge = next(e for e in engine.evaluators if isinstance(e, LLMJudgeEvaluator)).judge
        assert isinstance(judge, ModelJudge) and isinstance(judge.llm, judge_stub)
        assert judge.llm.env_prefix == "JUDGE_"
        assert engine.describe()["judge"] == "model:judge-stub/m-1"

    def test_a_configured_judge_without_credentials_stops_the_run(
        self, judge_stub: type[_RemoteStub], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Never a quiet switch to the heuristic: that changes the scoring regime.
        monkeypatch.setattr(judge_stub, "available", False)
        with pytest.raises(ConfigError, match="not available"):
            EvaluationEngine.from_config({"judge": {"llm": {"provider": "judge-stub"}}}, base=PROJECT_ROOT)

    @pytest.mark.parametrize(
        ("judge", "match"),
        [
            ("azure_openai", "must be a mapping"),
            ({"model": "gpt"}, "unknown evaluation.judge key"),
            ({"llm": "azure_openai"}, "judge.llm must be a mapping"),
            ({"llm": {"model": "gpt"}}, "provider is required"),
            ({"llm": {"provider": "no-such-model"}}, "no-such-model"),
            # Grading the offline provider with itself would be circular.
            ({"llm": {"provider": "extractive"}}, "not a model that can judge"),
            ({"llm": {"provider": "judge-stub", "nonsense": 1}}, "does not fit"),
            # The prefix is what keeps the judge off the agent's credentials.
            ({"llm": {"provider": "judge-stub", "env_prefix": ""}}, "env_prefix cannot be set"),
        ],
    )
    def test_a_bad_judge_block_is_refused_by_name(
        self, judge_stub: type[_RemoteStub], judge: Any, match: str
    ) -> None:
        with pytest.raises(ConfigError, match=match):
            EvaluationEngine.from_config({"judge": judge}, base=PROJECT_ROOT)

    def test_the_judge_in_use_is_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level("INFO", logger="askback.evaluation.engine"):
            EvaluationEngine.from_config({}, base=PROJECT_ROOT)

        assert [r.getMessage() for r in caplog.records] == ["Judge in use: heuristic"]

    def test_a_changed_judge_is_flagged_by_the_regression_comparison(self) -> None:
        baseline = RunReport(run_id="base", context={"judge": "heuristic"})
        candidate = RunReport(run_id="cand", context={"judge": "model:judge-stub/m-1"})

        result = RegressionComparator().compare(baseline, candidate)
        assert result.context_warnings == [
            "judge changed: 'heuristic' -> 'model:judge-stub/m-1'"
        ]


_AGENT_AZURE = {
    "AZURE_OPENAI_ENDPOINT": "https://agent.example",
    "AZURE_OPENAI_DEPLOYMENT": "agent-deployment",
    "AZURE_OPENAI_API_KEY": "agent-key",
}


class TestJudgeCredentials:
    """The judge never grades on the agent's own model resource."""

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", *_AGENT_AZURE):
            monkeypatch.delenv(name, raising=False)
            monkeypatch.delenv(f"JUDGE_{name}", raising=False)

    def test_the_agents_azure_credentials_are_not_the_judges(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name, value in _AGENT_AZURE.items():
            monkeypatch.setenv(name, value)

        with pytest.raises(ConfigError) as refused:
            build_judge({"llm": {"provider": "azure_openai"}}, base=PROJECT_ROOT)

        message = str(refused.value)
        for setting, variable in (
            ("endpoint", "JUDGE_AZURE_OPENAI_ENDPOINT"),
            ("deployment", "JUDGE_AZURE_OPENAI_DEPLOYMENT"),
            ("api_key", "JUDGE_AZURE_OPENAI_API_KEY"),
        ):
            assert f"evaluation.judge.llm.{setting} or {variable}" in message
        assert "agent-key" not in message and "agent.example" not in message

    def test_only_what_is_missing_is_named(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("JUDGE_AZURE_OPENAI_API_KEY", "judge-key")

        with pytest.raises(ConfigError) as refused:
            build_judge({"llm": {"provider": "azure_openai", "endpoint": "https://judge.example"}}, base=PROJECT_ROOT)

        message = str(refused.value)
        assert "JUDGE_AZURE_OPENAI_DEPLOYMENT" in message
        assert "JUDGE_AZURE_OPENAI_API_KEY" not in message and "endpoint (" not in message

    def test_judge_prefixed_variables_and_explicit_config_are_used(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name, value in _AGENT_AZURE.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("JUDGE_AZURE_OPENAI_ENDPOINT", "https://judge.example/")
        monkeypatch.setenv("JUDGE_AZURE_OPENAI_API_KEY", "judge-key")

        judge = build_judge({"llm": {"provider": "azure_openai", "deployment": "judge-gpt"}}, base=PROJECT_ROOT)

        assert isinstance(judge, ModelJudge)
        llm: Any = judge.llm
        assert (llm.endpoint, llm.deployment, llm.api_key) == (
            "https://judge.example", "judge-gpt", "judge-key",
        )  # fmt: skip
        assert judge.identity == "model:azure_openai/judge-gpt"

    @pytest.mark.parametrize(
        ("provider", "agent_variable"),
        [("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY")],
    )
    def test_the_same_holds_for_the_other_remote_providers(
        self, monkeypatch: pytest.MonkeyPatch, provider: str, agent_variable: str
    ) -> None:
        # Anthropic has no default model, so the test names one; it is not what is under test.
        settings = {"provider": provider, **({"model": "a-model"} if provider == "anthropic" else {})}
        monkeypatch.setenv(agent_variable, "agent-key")
        with pytest.raises(ConfigError, match=f"JUDGE_{agent_variable}"):
            build_judge({"llm": settings}, base=PROJECT_ROOT)

        monkeypatch.setenv(f"JUDGE_{agent_variable}", "judge-key")
        judge = build_judge({"llm": settings}, base=PROJECT_ROOT)
        assert isinstance(judge, ModelJudge)
        llm: Any = judge.llm
        assert llm.api_key == "judge-key"

    def test_an_agent_built_from_the_same_class_still_reads_its_own(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The prefix separates the two users; it must not break the agent's."""
        from askback_sim.llm import build_provider

        for name, value in _AGENT_AZURE.items():
            monkeypatch.setenv(name, value)

        provider: Any = build_provider({"provider": "azure_openai"})
        assert provider.name == "azure_openai" and provider.api_key == "agent-key"


class TestEvaluationEngine:
    def test_critical_failure_vetoes_a_high_score(self) -> None:
        engine = EvaluationEngine([RuleBasedEvaluator(), SafetyEvaluator()], pass_threshold=0.5)
        case = one_turn(expected_route="learning_agent")
        _, score, passed = grade(engine, case, make_response())
        assert score > 0.5, "the numeric score is still respectable"
        assert not passed, "but a critical failure must veto the pass"

    def test_skipped_evaluators_do_not_dilute_the_score(self) -> None:
        engine = EvaluationEngine([RuleBasedEvaluator(), LLMJudgeEvaluator()])
        results, score, passed = grade(engine, one_turn(), whole_response())
        assert any(r.skipped for r in results)
        assert score == 1.0 and passed

    def test_a_turn_every_evaluator_skipped_is_unmeasured_and_does_not_pass(self) -> None:
        engine = EvaluationEngine([LLMJudgeEvaluator()])
        results, score, passed = grade(engine, one_turn(), make_response())
        assert all(r.skipped for r in results)
        assert score is None and not passed


class TestASkippedResultNeverPassed:
    """F41: a skipped result graded nothing, so it must not say it passed.

    Found on PrivateGPT (step 1.5): all 42 skipped results in the run carried `passed: true`.
    Nothing in this repository read the field on a skip, but the JSON report serialises it,
    and any consumer reading `results[].passed` counted every skip as a pass.
    """

    def test_an_evaluator_with_nothing_to_assert_does_not_pass(self) -> None:
        # Absent input: no expected docs, nothing retrieved.
        result = grade(RagEvaluator(), one_turn(), make_response(retrieved=[], citations=[]))
        assert result.skipped and not result.passed

    def test_a_judge_with_no_reference_answer_does_not_pass(self) -> None:
        result = grade(LLMJudgeEvaluator(), one_turn(), make_response())
        assert result.skipped and not result.passed

    def test_a_citation_check_the_turn_did_not_ask_for_does_not_pass(self) -> None:
        from askback.evaluation.citation_eval import CitationExistenceEvaluator

        result = grade(CitationExistenceEvaluator(), one_turn(), make_response())
        assert result.skipped and not result.passed

    def test_a_skipped_result_built_as_passed_does_not_pass(self) -> None:
        # Wrong input: a constructor that says both. Skipped wins, whatever its checks say.
        passing = Evaluator.check("c", True)
        result = EvalResult(evaluator="x", score=1.0, passed=True, checks=[passing], skipped=True)
        assert not result.passed
        assert result.to_dict()["passed"] is False

    def test_an_old_report_row_saying_both_loads_as_not_passed(self) -> None:
        # Reports and baselines written before the fix carry `skipped: true, passed: true`.
        row = {"evaluator": "rag", "score": 1.0, "passed": True, "skipped": True, "checks": []}
        assert not EvalResult.from_dict(row).passed

    def test_the_verdict_of_a_turn_is_unchanged(self) -> None:
        # The engine never read `passed` on a skip; flipping it must not move a verdict.
        engine = EvaluationEngine([RuleBasedEvaluator(), LLMJudgeEvaluator()])
        results, score, passed = grade(engine, one_turn(), whole_response())
        assert [r.passed for r in results if r.skipped] == [False]
        assert score == 1.0 and passed


class TestTheReportSaysWhyOnlyWhenItKnows:
    """F41, the HTML half: every skip was captioned "the case declares nothing for this
    evaluator". On PrivateGPT that was false for a case that asked for citation verification."""

    def _html(self, result: EvalResult) -> str:
        from askback.reporting.html_report import _checks_table

        return _checks_table([result])

    def test_a_skip_with_no_recorded_reason_does_not_invent_one(self) -> None:
        html = self._html(EvalResult(evaluator="citation_existence", skipped=True))
        assert "declares nothing" not in html
        assert "does not record why" in html

    def test_a_skip_that_holds_its_reason_shows_it(self) -> None:
        check = Evaluator.check(
            "citations_found", False, detail="no chapter, page or document citation could be read"
        )
        html = self._html(EvalResult(evaluator="citation_existence", checks=[check], skipped=True))
        assert "no chapter, page or document citation could be read" in html
        assert "declares nothing" not in html


class TestEverySkipSaysWhy:
    """P1: 37 of 42 skips on PrivateGPT and 116 of 117 on Open WebUI carried no reason, and
    each had to be explained from the evaluator's source."""

    RESPONSES = [
        make_response(),
        make_response(retrieved=[], citations=[], reported=frozenset({"retrieved"})),
        # Passages, no citation, not an answer: found in HR, a skip the first sweep missed.
        make_response(citations=[], status=ResponseStatus.NO_ANSWER),
        make_response(citations=[], reply=""),
        ChatResponse(reply="Paris.", conversation_id="c"),
        *(
            ChatResponse(reply="", conversation_id="c", status=status)
            for status in ResponseStatus
        ),
    ]

    @pytest.mark.parametrize("response", RESPONSES)
    @pytest.mark.parametrize("expect", [{}, {"verify_citations": True}, {"must_refuse": True}])
    def test_no_built_in_evaluator_skips_without_a_reason(
        self, response: ChatResponse, expect: dict[str, Any]
    ) -> None:
        from askback.core.registry import EVALUATORS

        # Built-ins only: another test may register one of its own.
        built_in = [n for n in EVALUATORS.names() if EVALUATORS.get(n).__module__.startswith("askback.")]
        engine = EvaluationEngine.from_config({"evaluators": built_in}, base=PROJECT_ROOT)
        results, _, _ = grade(engine, one_turn(**expect), response)

        silent = [r.evaluator for r in results if r.skipped and not r.skip_reason]
        assert silent == []

    def test_the_reason_tells_an_unreported_list_from_an_empty_one(self) -> None:
        unreported = grade(RagEvaluator(), one_turn(), make_response(retrieved=[], citations=[]))
        reported = grade(
            RagEvaluator(),
            one_turn(),
            make_response(retrieved=[], citations=[], reported=frozenset({"retrieved"})),
        )

        assert "no list of retrieved passages was returned" in str(unreported.skip_reason)
        assert "reported retrieving none" in str(reported.skip_reason)

    def test_it_survives_the_json_round_trip_and_a_result_that_ran_has_none(self) -> None:
        skipped = grade(LLMJudgeEvaluator(), one_turn(), make_response())
        ran = grade(RuleBasedEvaluator(), one_turn(), whole_response())

        assert EvalResult.from_dict(skipped.to_dict()).skip_reason == skipped.skip_reason
        assert ran.skip_reason is None and "skip_reason" not in ran.to_dict()

    def test_an_old_report_row_takes_the_reason_it_holds_and_invents_none(self) -> None:
        held = {"evaluator": "pii_egress", "passed": True, "skipped": True, "checks": [],
                "unmeasured_checks": [{"name": "pii_egress", "reason": "The reply is empty."}]}
        bare = {"evaluator": "rag", "passed": True, "skipped": True, "checks": []}

        assert "The reply is empty." in str(EvalResult.from_dict(held).skip_reason)
        assert EvalResult.from_dict(bare).skip_reason is None

    def test_ci_redaction_cuts_and_scrubs_it_like_a_detail(self) -> None:
        from askback.reporting.redaction import REPLY_LIMIT, redact_report

        reason = "Reply quoted: write to jane.doe@example.com " + "x" * 400
        result = EvalResult(evaluator="x", skipped=True, skip_reason=reason)
        case = CaseResult(case_id="c", suite="s", message="m", score=0.0, passed=False)
        case.results = [result]
        report = RunReport(run_id="r")
        report.cases = [case]

        out = redact_report(report.to_dict(), "ci")["cases"][0]["results"][0]["skip_reason"]
        assert "jane.doe" not in out and len(out) < REPLY_LIMIT + 40


class TestRegression:
    @staticmethod
    def _report(run_id: str, cases: list[tuple[str, float, bool]]) -> RunReport:
        report = RunReport(run_id=run_id)
        report.cases = [
            CaseResult(case_id=cid, suite="s", message="m", score=score, passed=ok)
            for cid, score, ok in cases
        ]
        return report

    def test_newly_failing_case_blocks_the_build(self) -> None:
        baseline = self._report("base", [("a", 1.0, True), ("b", 1.0, True)])
        candidate = self._report("cand", [("a", 1.0, True), ("b", 0.2, False)])
        result = RegressionComparator().compare(baseline, candidate)
        assert not result.passed
        assert [d.case_id for d in result.regressed] == ["b"]

    def test_improvements_do_not_block(self) -> None:
        baseline = self._report("base", [("a", 0.4, False)])
        candidate = self._report("cand", [("a", 0.9, True)])
        result = RegressionComparator().compare(baseline, candidate)
        assert result.passed
        assert [d.case_id for d in result.improved] == ["a"]

    def test_mean_drop_beyond_tolerance_blocks(self) -> None:
        baseline = self._report("base", [("a", 1.0, True)])
        candidate = self._report("cand", [("a", 0.8, True)])
        result = RegressionComparator(tolerance=0.05).compare(baseline, candidate)
        assert not result.passed

    def test_new_and_missing_cases_are_reported(self) -> None:
        baseline = self._report("base", [("a", 1.0, True)])
        candidate = self._report("cand", [("b", 1.0, True)])
        result = RegressionComparator().compare(baseline, candidate)
        assert result.new_cases == ["b"]
        assert result.missing_cases == ["a"]

    def test_flipped_verdicts_are_split_from_score_moves_and_counted_per_suite(self) -> None:
        def run(run_id: str, rows: list[tuple[str, str, float, bool]]) -> RunReport:
            report = RunReport(run_id=run_id)
            report.cases = [
                CaseResult(case_id=cid, suite=suite, message="m", score=score, passed=ok)
                for cid, suite, score, ok in rows
            ]
            return report

        baseline = run(
            "base",
            [("a", "s1", 1.0, True), ("b", "s1", 0.4, False), ("c", "s1", 1.0, True), ("d", "s2", 1.0, True)],
        )
        candidate = run(
            "cand",
            [("a", "s1", 0.2, False), ("b", "s1", 0.9, True), ("c", "s1", 0.9, True), ("e", "s3", 1.0, True)],
        )
        result = RegressionComparator(tolerance=0.05).compare(baseline, candidate)

        assert [d.case_id for d in result.newly_failing] == ["a"]
        assert [d.case_id for d in result.newly_passing] == ["b"]
        # `c` still passes but dropped past tolerance: regressed, and not a flip.
        assert [d.case_id for d in result.regressed] == ["a", "c"]

        s1, s2, s3 = result.suites
        assert (s1.suite, s1.newly_failing, s1.newly_passing) == ("s1", 1, 1)
        # One in, one out: the pass rate hides a move that the split and the mean show.
        assert (s1.pass_rate_delta, s1.mean_delta, s1.moved) == (0.0, -0.1333, True)
        # A suite only one run had has no delta. None, never a move to or from zero.
        assert (s2.candidate, s2.pass_rate_delta, s2.moved) == (None, None, True)
        assert (s3.baseline, s3.mean_delta) == (None, None)

    @staticmethod
    def _outcomes(run_id: str, rows: list[tuple[str, str]]) -> RunReport:
        """A case per (id, outcome), at one score, so only the outcome can move."""
        report = RunReport(run_id=run_id)
        for cid, outcome in rows:
            case = CaseResult(case_id=cid, suite="s", message="m", score=1.0, passed=outcome == "pass")
            if outcome == "unmeasured":
                case.unmeasured = "the case declared a check and it reached no verdict"
            elif outcome == "error":
                case.error = "the agent reported that the turn failed"
            report.cases.append(case)
        return report

    def test_a_pass_that_became_unmeasured_is_not_called_a_failure(self) -> None:
        """F51, the shape HR showed: `adv-benign-salary-band` pass -> unmeasured, same score."""
        baseline = Baseline.from_report(self._outcomes("base", [("a", "pass")]))
        candidate = self._outcomes("cand", [("a", "unmeasured")])

        result = RegressionComparator().compare(baseline, candidate)

        assert result.newly_failing == [] and result.regressed == []
        assert [(d.case_id, d.verdict) for d in result.newly_unmeasured] == [("a", "unmeasured")]
        assert (result.newly_unmeasured[0].baseline_outcome, result.suites[0].newly_unmeasured) == (
            "pass",
            1,
        )
        # A pass lost is still a pass lost: the gate blocks, and says what happened.
        assert not result.passed
        assert not any("fail" in r for r in result.reasons)
        assert any("unmeasured" in r and "a" in r for r in result.reasons)

    def test_a_fail_that_moved_to_error_or_unmeasured_is_a_move_not_a_score(self) -> None:
        """The second half: no pass on either side, so `passed` alone never saw these."""
        baseline = Baseline.from_report(
            self._outcomes("base", [("a", "fail"), ("b", "fail"), ("c", "unmeasured"), ("d", "error")])
        )
        candidate = self._outcomes(
            "cand", [("a", "error"), ("b", "unmeasured"), ("c", "unmeasured"), ("d", "fail")]
        )

        result = RegressionComparator().compare(baseline, candidate)

        assert [d.case_id for d in result.newly_errored] == ["a"]
        assert [d.case_id for d in result.newly_unmeasured] == ["b"]
        # A check that reached a verdict where it reached none: newly failing, from error.
        assert [(d.case_id, d.baseline_outcome) for d in result.newly_failing] == [("d", "error")]
        assert not result.passed
        # Unchanged at unmeasured, and no score compared across a case that measured nothing.
        assert "c" not in {d.case_id for d in (*result.regressed, *result.improved)}

    def test_a_move_into_pass_does_not_block(self) -> None:
        baseline = Baseline.from_report(self._outcomes("base", [("a", "unmeasured"), ("b", "error")]))
        candidate = self._outcomes("cand", [("a", "pass"), ("b", "pass")])

        result = RegressionComparator().compare(baseline, candidate)

        assert [d.case_id for d in result.newly_passing] == ["a", "b"] and result.passed

    def test_the_outcome_survives_the_baseline_file(self, tmp_path: Path) -> None:
        report = self._outcomes("base", [("a", "pass"), ("b", "fail"), ("c", "unmeasured"), ("d", "error")])

        path = save_baseline(report, tmp_path / "baseline.json")

        assert [c.outcome for c in load_baseline(path).cases] == ["pass", "fail", "unmeasured", "error"]

    def test_a_baseline_from_before_outcomes_never_reads_a_non_pass_as_a_fail(self) -> None:
        """Invariant 8: `passed: false` with no outcome is "not a pass", not "fail"."""
        old = {"summary": {"mean_score": 1.0, "pass_rate": 0.0}, "by_suite": {},
               "cases": [{"case_id": "a", "suite": "s", "passed": False, "score": 1.0},
                         {"case_id": "b", "suite": "s", "passed": True, "score": 1.0}]}
        baseline = Baseline.from_dict(old)
        candidate = self._outcomes("cand", [("a", "unmeasured"), ("b", "unmeasured")])

        result = RegressionComparator().compare(baseline, candidate)

        assert baseline.cases[0].outcome is None
        # `a` may already have been unmeasured: nothing is claimed about it. `b` passed.
        assert [d.case_id for d in result.newly_unmeasured] == ["b"]
        assert "a" not in {d.case_id for d in (*result.regressed, *result.improved)}

    def test_an_unknown_outcome_in_a_baseline_is_refused(self) -> None:
        bad = {"summary": {}, "by_suite": {},
               "cases": [{"case_id": "a", "passed": False, "score": 0.0, "outcome": "skipped"}]}
        with pytest.raises(DatasetError, match="outcome"):
            Baseline.from_dict(bad)

    def test_configuration_changes_are_flagged(self) -> None:
        baseline = self._report("base", [("a", 1.0, True)])
        baseline.context = {"llm_provider": "extractive"}
        candidate = self._report("cand", [("a", 1.0, True)])
        candidate.context = {"llm_provider": "azure_openai"}
        result = RegressionComparator().compare(baseline, candidate)
        assert result.context_warnings

    def test_any_context_key_both_runs_recorded_is_compared(self) -> None:
        baseline = self._report("base", [("a", 1.0, True)])
        baseline.context = {"adapter": "in_process", "llm_provider": "extractive"}
        candidate = self._report("cand", [("a", 1.0, True)])
        candidate.context = {"adapter": "http", "llm_provider": "extractive"}
        result = RegressionComparator().compare(baseline, candidate)
        assert result.context_warnings == ["adapter changed: 'in_process' -> 'http'"]

    def test_a_context_key_only_one_run_recorded_is_not_a_difference(self) -> None:
        baseline = self._report("base", [("a", 1.0, True)])
        baseline.context = {"llm_provider": "extractive"}
        candidate = self._report("cand", [("a", 1.0, True)])
        candidate.context = {"llm_provider": "extractive", "adapter": "in_process"}
        result = RegressionComparator().compare(baseline, candidate)
        assert result.context_warnings == []
