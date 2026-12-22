from types import SimpleNamespace

import pytest

from documind.config import settings
from documind.services import answering


EVIDENCE = [{
    "filename": "handbook.pdf",
    "page_number": 4,
    "text": "Eligible employees receive twenty days of annual leave.",
}]


class FakeResponses:
    def __init__(self, output_text=None, error=None):
        self.output_text = output_text
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(output_text=self.output_text)


class FakeClient:
    def __init__(self, output_text=None, error=None):
        self.responses = FakeResponses(output_text, error)


class FakeOllamaResponse:
    def __init__(self, payload=None, status_code=200, error=None):
        self.payload = payload or {}
        self.status_code = status_code
        self.ok = status_code < 400
        self.error = error

    def json(self):
        if self.error:
            raise ValueError("invalid JSON")
        return self.payload


def set_openai_auto(monkeypatch, client):
    monkeypatch.setattr(settings, "answer_provider", "auto")
    monkeypatch.setattr(answering, "client_or_none", lambda: client)


def test_no_evidence_refuses_without_calling_provider(monkeypatch):
    def should_not_call():
        raise AssertionError("provider must not be called without evidence")
    monkeypatch.setattr(answering, "client_or_none", should_not_call)
    decision = answering.generate_answer("What is in the file?", [])
    assert decision.status == "insufficient_evidence"
    assert "couldn't find" in decision.answer
    assert decision.supporting_indices == ()


def test_valid_grounded_claim_renders_citation_and_structured_request(monkeypatch):
    payload = '{"abstain":false,"abstain_reason":"none","claims":[{"text":"twenty days of annual leave.","evidence":[{"source":1,"quote":"twenty days of annual leave."}]}]}'
    client = FakeClient(payload)
    set_openai_auto(monkeypatch, client)
    decision = answering.generate_answer("How much leave?", EVIDENCE)
    assert decision.status == "answerable"
    assert decision.mode == "llm"
    assert decision.answer.endswith("[1]")
    assert decision.supporting_indices == (1,)
    call = client.responses.calls[0]
    assert call["model"] == settings.openai_chat_model
    assert call["text"]["format"]["type"] == "json_schema"
    assert call["text"]["format"]["strict"] is True
    assert call["text"]["format"]["schema"]["required"] == ["abstain", "abstain_reason", "claims"]
    assert EVIDENCE[0]["text"] in call["input"]
    assert "handbook.pdf — page 4" not in call["input"]
    assert "First decide whether" in call["instructions"]


def test_auto_provider_without_credentials_abstains_without_claiming_sources(monkeypatch):
    monkeypatch.setattr(settings, "answer_provider", "auto")
    monkeypatch.setattr(answering, "client_or_none", lambda: None)
    decision = answering.generate_answer("How much leave?", EVIDENCE)
    assert decision.status == "unverified"
    assert decision.mode == "no-answer"
    assert decision.supporting_indices == ()


def test_provider_abstention_returns_no_answer(monkeypatch):
    client = FakeClient('{"abstain":true,"abstain_reason":"insufficient_evidence","claims":[]}')
    set_openai_auto(monkeypatch, client)
    decision = answering.generate_answer("Who provides contractor leave?", EVIDENCE)
    assert decision.status == "insufficient_evidence"
    assert decision.mode == "no-answer"
    assert "not provide enough evidence" in decision.answer


@pytest.mark.parametrize(("question", "evidence", "reason", "expected"), [
    ("What is the contractor leave allowance?", [{"filename":"people.pdf","page_number":4,"text":"Contractors follow individual agreements; no standard contractor annual-leave allowance is specified."}], "insufficient_evidence", "not provide enough evidence"),
    ("What approval threshold applies?", [{"filename":"purchasing.pdf","page_number":2,"text":"A manager approves purchases up to 5,000 dollars."},{"filename":"finance.pdf","page_number":5,"text":"Expense claims above 2,000 dollars require finance review."}], "ambiguous", "ambiguous"),
    ("Which North Annex office temperature rule is current?", [{"filename":"facilities.pdf","page_number":10,"text":"Occupied offices are normally maintained between 20 and 24 degrees Celsius."},{"filename":"appendix.pdf","page_number":3,"text":"The North Annex appendix recommends 19 to 22 degrees and has no effective date."}], "contradictory", "conflicting information"),
])
def test_abstains_for_incomplete_ambiguous_and_conflicting_evidence(question, evidence, reason, expected, monkeypatch):
    client = FakeClient(f'{{"abstain":true,"abstain_reason":"{reason}","claims":[]}}')
    set_openai_auto(monkeypatch, client)
    decision = answering.generate_answer(question, evidence)
    assert decision.status == reason
    assert decision.mode == "no-answer"
    assert expected in decision.answer
    assert decision.supporting_indices == ()
    prompt = client.responses.calls[0]["instructions"].lower()
    assert "ambiguous" in prompt and "disagree" in prompt


@pytest.mark.parametrize("payload", [
    '{"abstain":false,"abstain_reason":"none","claims":[{"text":"Contractors get 45 days.","evidence":[{"source":2,"quote":"twenty days"}]}]}',
    '{"abstain":false,"abstain_reason":"none","claims":[{"text":"Contractors get 45 days.","evidence":[{"source":1,"quote":"The document says contractors get 45 days"}]}]}',
    '{"abstain":false,"abstain_reason":"none","claims":[{"text":"Contractors get 45 days.","evidence":[{"source":1,"quote":"Eligible employees receive twenty days of annual leave."}]}]}',
    '{"abstain":false,"abstain_reason":"none","claims":[{"text":"Unsupported claim with no citation.","evidence":[]}]}',
    '{"abstain":true,"abstain_reason":"ambiguous","claims":[{"text":"Here is a guess.","evidence":[]}]}',
    "not-json",
])
def test_unsupported_malformed_or_invalid_citation_falls_back(payload, monkeypatch):
    set_openai_auto(monkeypatch, FakeClient(payload))
    decision = answering.generate_answer("Who provides contractor leave?", EVIDENCE)
    assert decision.status == "unverified"
    assert decision.mode == "no-answer"
    assert "not as sources supporting an answer" in decision.answer
    assert decision.supporting_indices == ()


def test_provider_timeout_abstains_and_leaves_candidates_unverified(monkeypatch):
    set_openai_auto(monkeypatch, FakeClient(error=TimeoutError("request timed out")))
    decision = answering.generate_answer("How much leave?", EVIDENCE)
    assert decision.status == "unverified"
    assert decision.mode == "no-answer"
    assert "can't verify" in decision.answer


def test_explicit_openai_answer_provider_without_key_is_configuration_error(monkeypatch):
    monkeypatch.setattr(settings, "answer_provider", "openai")
    monkeypatch.setattr(answering, "client_or_none", lambda: None)
    with pytest.raises(answering.AnswerConfigurationError):
        answering.generate_answer("How much leave?", EVIDENCE)


def test_explicit_extractive_mode_does_not_call_provider(monkeypatch):
    monkeypatch.setattr(settings, "answer_provider", "extractive")
    monkeypatch.setattr(answering, "client_or_none", lambda: pytest.fail("should not call provider"))
    decision = answering.generate_answer("How much leave?", EVIDENCE)
    assert decision.status == "unverified"
    assert decision.mode == "no-answer"
    assert "unverified matches" in decision.answer


def test_ollama_uses_native_chat_schema_timeout_and_model_without_openai_client(monkeypatch):
    payload = {
        "abstain": False,
        "abstain_reason": "none",
        "claims": [{
            "text": "The encrypted backups are kept for thirty days.",
            "evidence": [{"source": 1, "quote": "The encrypted backups are kept for thirty days."}],
            "calculation": None,
        }],
    }
    captured = {}

    def fake_post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return FakeOllamaResponse({"message": {"content": json.dumps(payload)}})

    import json
    monkeypatch.setattr(settings, "answer_provider", "ollama")
    monkeypatch.setattr(settings, "ollama_model", "mock-qwen")
    monkeypatch.setattr(settings, "ollama_timeout_seconds", 17.0)
    monkeypatch.setattr(settings, "ollama_max_retries", 0)
    monkeypatch.setattr(answering, "client_or_none", lambda: pytest.fail("Ollama must not require OpenAI"))
    monkeypatch.setattr(answering.requests, "post", fake_post)

    decision = answering.generate_answer("How long are backups kept?", [{
        "filename": "policy.pdf", "page_number": 2,
        "text": "The encrypted backups are kept for thirty days.",
    }])

    assert decision.status == "answerable"
    assert decision.mode == "llm"
    assert decision.supporting_indices == (1,)
    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["timeout"] == 17.0
    assert captured["json"]["model"] == "mock-qwen"
    assert captured["json"]["stream"] is False
    assert captured["json"]["options"] == {"temperature": 0, "num_ctx": settings.ollama_context_tokens}
    assert "calculation" in captured["json"]["format"]["properties"]["claims"]["items"]["properties"]


def test_ollama_validates_cited_numeric_aggregation_from_worded_values():
    evidence = [{
        "filename": "people-guide.pdf", "page_number": 11,
        "text": "The primary caregiver receives sixteen weeks of paid parental leave; the secondary caregiver receives six weeks.",
    }]
    quote_primary = "The primary caregiver receives sixteen weeks of paid parental leave;"
    quote_secondary = "the secondary caregiver receives six weeks."
    payload = {
        "abstain": False,
        "abstain_reason": "none",
        "claims": [{
            "text": "Together, the two paid leave periods total 22 weeks.",
            "evidence": [
                {"source": 1, "quote": quote_primary},
                {"source": 1, "quote": quote_secondary},
            ],
            "calculation": {
                "operation": "sum",
                "inputs": [
                    {"source": 1, "quote": quote_primary, "value": 16},
                    {"source": 1, "quote": quote_secondary, "value": 6},
                ],
                "result": 22,
                "unit": "weeks",
            },
        }],
    }
    decision = answering._grounded_claims(payload, evidence)
    assert decision.status == "answerable"
    assert decision.supporting_indices == (1,)
    assert decision.answer.endswith("[1]")


def test_ollama_arithmetic_question_cannot_pass_with_a_direct_quote_alone():
    evidence = [{"text": "Team A handled 3 cases and Team B handled 2 cases."}]
    payload = {
        "abstain": False,
        "abstain_reason": "none",
        "claims": [{
            "text": "Team A handled 3 cases and Team B handled 2 cases.",
            "evidence": [{"source": 1, "quote": evidence[0]["text"]}],
            "calculation": None,
        }],
    }
    with pytest.raises(ValueError, match="requires a validated calculation"):
        answering._grounded_claims(payload, evidence, require_calculation=True)


def test_ollama_can_validate_simple_two_amount_sum_when_small_model_repeats_exact_evidence():
    evidence = [{
        "filename": "people-guide.pdf", "page_number": 11,
        "text": "The primary caregiver receives sixteen weeks of paid parental leave; the secondary caregiver receives six weeks.",
    }]
    quote = evidence[0]["text"]
    payload = {
        "abstain": False,
        "abstain_reason": "none",
        "claims": [{"text": quote, "evidence": [{"source": 1, "quote": quote}], "calculation": None}],
    }

    assert answering._two_amounts_for_requested_sum(
        "If both parental leave periods are added together, how many weeks are provided?", payload, evidence,
    )
    decision = answering._grounded_claims(payload, evidence, require_calculation=True)
    assert decision.status == "answerable"
    assert "22 weeks" in decision.answer
    assert decision.supporting_indices == (1,)


def test_ollama_repairs_abstained_calculation_only_from_two_exact_cited_inputs():
    evidence = [
        {"filename": "hr.pdf", "page_number": 1,
         "text": "The primary caregiver receives sixteen weeks of paid parental leave;"},
        {"filename": "hr.pdf", "page_number": 1,
         "text": "The secondary caregiver receives six weeks."},
    ]
    payload = {
        "abstain": True,
        "abstain_reason": "none",
        "claims": [{
            "text": "The primary caregiver receives sixteen weeks and the secondary caregiver receives six weeks.",
            "evidence": [{"source": 1, "quote": "The primary caregiver receives sixteen weeks of paid parental leave; "
                         "The secondary caregiver receives six weeks."}],
            "calculation": {
                "operation": "sum",
                "inputs": [
                    {"source": 1, "quote": evidence[0]["text"], "value": 16},
                    {"source": 2, "quote": evidence[1]["text"], "value": 6},
                ],
                "result": 22,
                "unit": "weeks",
            },
        }],
    }

    assert answering._normalize_ollama_sum("How many weeks altogether do the two allowances provide?", payload, evidence)
    decision = answering._grounded_claims(payload, evidence, require_calculation=True)
    assert decision.status == "answerable"
    assert "22 weeks" in decision.answer
    assert decision.supporting_indices == (1, 2)


def test_ollama_repairs_sum_of_two_values_in_one_exact_quote():
    evidence = [{"text": (
        "The primary caregiver receives sixteen weeks of paid parental leave; "
        "the secondary caregiver receives six weeks."
    )}]
    quote = evidence[0]["text"]
    payload = {
        "abstain": False, "abstain_reason": "none",
        "claims": [{"text": quote, "evidence": [{"source": 1, "quote": quote}], "calculation": {
            "operation": "sum",
            "inputs": [
                {"source": 1, "quote": quote, "value": 16},
                {"source": 1, "quote": quote, "value": 6},
            ],
            "result": 22, "unit": "weeks",
        }}],
    }

    assert answering._normalize_ollama_sum("How many weeks altogether?", payload, evidence)
    decision = answering._grounded_claims(payload, evidence, require_calculation=True)
    assert decision.status == "answerable"
    assert "22 weeks" in decision.answer


def test_ollama_canonicalizes_heading_quote_and_inconsistent_nonabstaining_reason():
    evidence = [{"text": "The recovery point objective is one hour."}]
    payload = {
        "abstain": False,
        "abstain_reason": "ambiguous",
        "claims": [{
            "text": "The recovery point objective is one hour.",
            "evidence": [{
                "source": 1,
                "quote": "incident_playbook.pdf — page 2\nThe recovery point objective is one hour.",
            }],
            "calculation": None,
        }],
    }
    answering._canonicalize_ollama_quotes(payload, evidence)
    decision = answering._grounded_claims(payload, evidence)
    assert payload["abstain_reason"] == "none"
    assert payload["claims"][0]["evidence"][0]["quote"] == evidence[0]["text"]
    assert decision.status == "answerable"
    assert decision.supporting_indices == (1,)


def test_ollama_scope_guard_rejects_attribute_mismatch_and_out_of_scope_terms():
    production = "Staging database recovery point objective is four hours."
    missing = answering._uncovered_question_terms(
        "What is the staging database recovery time objective?", [production],
    )
    assert "time" in missing

    revenue_missing = answering._uncovered_question_terms(
        "What was Northstar Learning Lab's annual revenue?",
        ["Northstar Learning Lab retains encrypted course-platform backups for thirty days."],
    )
    assert {"annual", "revenue"}.issubset(revenue_missing)


def test_ollama_scope_guard_allows_question_terms_present_in_selected_source():
    source = (
        "Eligible employees may work remotely up to two days each week after their manager approves the arrangement."
    )
    assert answering._uncovered_question_terms(
        "How many days each week may eligible employees work remotely?", [source],
    ) == []


def test_ollama_rejects_recovery_point_quote_for_recovery_time_question(monkeypatch):
    import json

    source = "The staging database is backed up nightly and has a four-hour recovery point objective."
    payload = {
        "abstain": False,
        "abstain_reason": "none",
        "claims": [{
            "text": "The staging database has a four-hour recovery time objective.",
            "evidence": [{"source": 1, "quote": source}],
            "calculation": None,
        }],
    }
    monkeypatch.setattr(settings, "answer_provider", "ollama")
    monkeypatch.setattr(answering.requests, "post", lambda *_args, **_kwargs: FakeOllamaResponse({
        "message": {"content": json.dumps(payload)},
    }))
    decision = answering.generate_answer("What is the staging database recovery time objective?", [{
        "filename": "incident_playbook.pdf", "page_number": 17, "text": source,
    }])

    assert decision.status == "insufficient_evidence"
    assert decision.supporting_indices == ()
    assert "key detail" in decision.answer


def test_ollama_sum_normalization_rejects_wrong_or_unquoted_operands():
    evidence = [{"text": "Team A handled 16 cases."}, {"text": "Team B handled 6 cases."}]
    payload = {
        "abstain": False, "abstain_reason": "none",
        "claims": [{"text": "Total is 23 cases.", "evidence": [], "calculation": {
            "operation": "sum",
            "inputs": [
                {"source": 1, "quote": evidence[0]["text"], "value": 16},
                {"source": 2, "quote": "Team C handled 6 cases.", "value": 6},
            ],
            "result": 23, "unit": "cases",
        }}],
    }
    assert not answering._normalize_ollama_sum("What is the total number of cases?", payload, evidence)


def test_ollama_sum_fallback_requires_exactly_two_explicit_amounts_and_one_unit():
    evidence = [{"text": "Team A handled 3 cases, Team B handled 2 cases, and Team C handled 1 case."}]
    payload = {
        "abstain": False, "abstain_reason": "none",
        "claims": [{"text": evidence[0]["text"], "evidence": [{"source": 1, "quote": evidence[0]["text"]},], "calculation": None}],
    }
    assert not answering._two_amounts_for_requested_sum("What is the total number of cases?", payload, evidence)
    assert payload["claims"][0]["calculation"] is None


def test_ollama_rejects_calculation_with_wrong_result_or_uncited_input():
    evidence = [{"text": "Team A handled 16 cases; Team B handled 6 cases."}]
    references = [
        {"source": 1, "quote": "Team A handled 16 cases;"},
        {"source": 1, "quote": "Team B handled 6 cases."},
    ]
    calculation = {
        "operation": "sum",
        "inputs": [
            {"source": 1, "quote": references[0]["quote"], "value": 16},
            {"source": 1, "quote": references[1]["quote"], "value": 6},
        ],
        "result": 23,
        "unit": "cases",
    }
    with pytest.raises(ValueError, match="does not match"):
        answering._validated_calculation("The total is 23 cases.", references, calculation, evidence)

    calculation["inputs"][1]["quote"] = "Team C handled 6 cases."
    with pytest.raises(ValueError, match="not present in its source"):
        answering._validated_calculation("The total is 22 cases.", references, calculation, evidence)


def test_ollama_retries_transient_status_only_with_bounded_attempts(monkeypatch):
    responses = [FakeOllamaResponse(status_code=503), FakeOllamaResponse({"message": {"content": "{}"}})]
    calls = []
    monkeypatch.setattr(settings, "ollama_max_retries", 1)
    monkeypatch.setattr(answering, "time", type("FakeTime", (), {"sleep": staticmethod(lambda _seconds: None)}))
    monkeypatch.setattr(answering.requests, "post", lambda *_args, **_kwargs: (calls.append(1) or responses.pop(0)))
    raw = answering._ollama_chat("question", "context", {}, "instructions")
    assert raw == "{}"
    assert len(calls) == 2


def test_ollama_connection_and_missing_model_errors_are_actionable(monkeypatch):
    monkeypatch.setattr(settings, "ollama_max_retries", 0)
    monkeypatch.setattr(answering.requests, "post", lambda *_args, **_kwargs: (_ for _ in ()).throw(answering.requests.ConnectionError()))
    with pytest.raises(answering.AnswerConfigurationError, match="Start Ollama"):
        answering._ollama_chat("q", "c", {}, "i")

    monkeypatch.setattr(answering.requests, "post", lambda *_args, **_kwargs: FakeOllamaResponse(status_code=404))
    with pytest.raises(answering.AnswerConfigurationError, match="ollama pull qwen2.5:3b"):
        answering._ollama_chat("q", "c", {}, "i")


def test_ollama_provider_http_and_malformed_response_errors_propagate(monkeypatch):
    monkeypatch.setattr(settings, "ollama_max_retries", 0)
    monkeypatch.setattr(answering.requests, "post", lambda *_args, **_kwargs: FakeOllamaResponse(status_code=500))
    with pytest.raises(answering.AnswerProviderError, match="HTTP 500"):
        answering._ollama_chat("q", "c", {}, "i")

    monkeypatch.setattr(answering.requests, "post", lambda *_args, **_kwargs: FakeOllamaResponse(error=True))
    with pytest.raises(answering.AnswerProviderError, match="malformed chat response"):
        answering._ollama_chat("q", "c", {}, "i")
