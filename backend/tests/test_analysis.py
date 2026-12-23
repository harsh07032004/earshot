import json
from types import SimpleNamespace

import pytest
from conftest import CHURN
from earshot.analysis import Analysis, GeminiAnalyzer, RulesAnalyzer, Signal, ground
from pydantic import ValidationError


def result(**over):
    return Analysis(**{"sentiment": 0, "intent": "general", "churn_risk": "low", "quality_score": 50,
                       "summary": "s", "next_action": "n", "signals": [], **over})


def test_quotes_that_are_not_in_the_transcript_are_dropped():
    r = ground(result(signals=[
        Signal(kind="churn", label="cancellation", quote="I want to  CANCEL"),
        Signal(kind="churn", label="cancellation", quote="I will sue you"),
        Signal(kind="objection", label="made up label", quote="too expensive")]), CHURN)
    assert [(s.label, s.quote) for s in r.signals] == [
        ("cancellation", "I want to  CANCEL"), ("other", "too expensive")]


def test_every_rule_quote_is_grounded():
    r = RulesAnalyzer().analyze(CHURN)
    assert r.signals and ground(r, CHURN).signals == r.signals


def test_rules_flag_compliance_only_for_the_agent():
    a = RulesAnalyzer().analyze("Agent: I guarantee you results. Read me your card number.\nCustomer: ok, good")
    c = RulesAnalyzer().analyze("Customer: Do you guarantee you results?\nAgent: No.")
    assert {s.label for s in a.signals} == {"guarantee_claim", "card_details"} and a.quality_score < 20
    assert not c.signals


def test_empty_or_unstructured_text_does_not_crash():
    assert RulesAnalyzer().analyze("no speakers here").signals == []


class FakeClient:
    def __init__(self, text):
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._call)
        self.text = text

    def _call(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=self.text)


def test_gemini_request_and_parsing():
    client = FakeClient(json.dumps(result(summary="ok").model_dump()))
    assert GeminiAnalyzer(client, "some-model").analyze(CHURN).summary == "ok"
    call = client.calls[0]
    assert call["model"] == "some-model" and call["config"].response_schema is Analysis
    assert CHURN in call["contents"]


@pytest.mark.parametrize("text", ["", "{", '{"sentiment": 9}'])
def test_a_bad_model_reply_raises_so_it_is_retried(text):
    with pytest.raises(ValidationError):
        GeminiAnalyzer(FakeClient(text), "m").analyze(CHURN)
