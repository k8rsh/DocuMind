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
    assert "handbook.pdf — page 4" in call["input"]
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
