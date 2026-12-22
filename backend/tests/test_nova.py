"""The Nova adapter, with a stand-in for AWS. No test ever calls Bedrock."""

from datetime import date

import pytest
from botocore.exceptions import ClientError, NoCredentialsError

from app import llm, nova
from app.config import settings
from app.llm import Claim, ModelFailed, Reading
from app.nova import NovaModel


class Bedrock:
    """Gives the reply it was told to, and keeps the requests."""

    def __init__(self):
        self.requests, self.input, self.stop, self.error = [], {}, "tool_use", None

    def converse(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        content = [{"toolUse": {"name": "form", "toolUseId": "1", "input": self.input}}]
        return {"output": {"message": {"content": content}}, "stopReason": self.stop, "usage": {}}


@pytest.fixture
def bedrock(monkeypatch):
    fake = Bedrock()
    monkeypatch.setattr(nova, "client", lambda: fake)
    return fake


@pytest.mark.parametrize(
    ("filled_in", "expected"),
    [
        ({"intent": "current"}, Reading("current")),
        ({"intent": "current", "as_of": ""}, Reading("current")),
        ({"intent": "current", "as_of": "null"}, Reading("current")),
        ({"intent": "as_of", "as_of": "2025-11-27"}, Reading("as_of", date(2025, 11, 27))),
    ],
)
def test_reads_a_question(bedrock, filled_in, expected):
    bedrock.input = filled_in
    assert NovaModel().classify("?") == expected


def test_answers_from_numbered_passages(bedrock):
    bedrock.input = {"claims": [{"text": "Yes.", "source": 2, "quote": "second passage"}]}
    claims = NovaModel().answer("Is it?", ["The first passage", "The second passage"])
    assert claims == [Claim("Yes.", 2, "second passage")]
    [request] = bedrock.requests
    sent = request["messages"][0]["content"][0]["text"]
    assert '<passage number="2">\nThe second passage' in sent and sent.endswith("Is it?")
    assert request["inferenceConfig"]["maxTokens"] and request["modelId"] == settings.nova_model


def test_numbers_passages_through_all_versions(bedrock):
    bedrock.input = {"claims": []}
    assert NovaModel().compare("What changed?", [["old", "also old"], ["new"]]) == []
    sent = bedrock.requests[0]["messages"][0]["content"][0]["text"]
    assert 'VERSION 2\n\n<passage number="3">\nnew' in sent


@pytest.mark.parametrize(
    "filled_in",
    [{}, {"claims": "none"}, {"claims": [{"text": "No quote", "source": 1}]}],
)
def test_a_badly_filled_in_form_is_a_failure(bedrock, filled_in):
    bedrock.input = filled_in
    with pytest.raises(ModelFailed):
        NovaModel().answer("?", ["text"])


def test_a_reply_that_was_cut_off_is_a_failure(bedrock):
    bedrock.input, bedrock.stop = {"claims": []}, "max_tokens"
    with pytest.raises(ModelFailed):
        NovaModel().answer("?", ["text"])


@pytest.mark.parametrize(
    "error",
    [NoCredentialsError(), ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")],
)
def test_the_user_sees_a_failure_not_a_not_found(client, signup, bedrock, monkeypatch, error):
    monkeypatch.setattr(settings, "llm", "nova")
    bedrock.error = error
    response = client.post("/ask", json={"question": "How much leave?"}, headers=signup().headers)
    assert response.status_code == 503
    assert "Throttling" not in response.text and "credentials" not in response.text


def test_nova_counts_against_the_daily_limit(bedrock, monkeypatch):
    monkeypatch.setattr(settings, "llm", "nova")
    monkeypatch.setattr(settings, "daily_model_calls", 0)
    with pytest.raises(llm.DailyLimitReached):
        llm.get_model().classify("?")
    assert bedrock.requests == []
