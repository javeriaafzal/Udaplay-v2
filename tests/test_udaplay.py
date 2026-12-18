import io
import json
import os
import sys
import urllib.error
from pathlib import Path

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from moto import mock_aws

os.environ.update(
    CHAT_MODEL_ID="global.chat", EMBED_MODEL_ID="embed", SESSIONS_TABLE="sessions",
    MODEL_EXTRA_FIELDS='{"thinking": {"type": "disabled"}}', TAVILY_PARAMETER="/tavily",
    AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test",
)
ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import agent  # noqa: E402
import app  # noqa: E402
import bedrock  # noqa: E402
import game_store  # noqa: E402
import udaplay  # noqa: E402
import web_search  # noqa: E402

WORDS = ["zelda", "elden", "hades", "published"]
WEB = {"results": [{"title": "Celeste", "url": "https://example.com/c", "content": "Out 2018"}]}


def verdict(level, confidence=0.9, query="q"):
    return json.dumps({"sufficiency": level, "confidence": confidence,
                       "rationale": "r", "search_query": query})


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """Fake AWS (moto) and fake word-count embeddings."""
    monkeypatch.setattr(game_store, "_index", None)
    monkeypatch.setattr(web_search, "_api_key", None)
    monkeypatch.setattr(bedrock, "embed", lambda t: [float(w in t.lower()) for w in WORDS])
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="sessions", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"}
                                  for n in ("session_id", "asked_at")],
            KeySchema=[{"AttributeName": "session_id", "KeyType": "HASH"},
                       {"AttributeName": "asked_at", "KeyType": "RANGE"}],
        )
        yield


@pytest.fixture
def model(monkeypatch):
    """Queue model replies; records the prompts sent."""
    replies, prompts = [], []

    def generate(system, prompt, max_tokens=1024):
        prompts.append(prompt)
        return replies.pop(0), False
    monkeypatch.setattr(bedrock, "generate", generate)
    generate.replies, generate.prompts = replies, prompts
    yield generate
    assert not replies


@pytest.fixture
def tavily(monkeypatch):
    sent = []

    def urlopen(request, timeout):
        sent.append(request)
        return io.BytesIO(json.dumps(WEB).encode())
    monkeypatch.setattr(web_search.urllib.request, "urlopen", urlopen)
    return sent


def call(**body):
    res = app.handler({"body": json.dumps(body)}, None)
    return res["statusCode"], json.loads(res["body"])


def add_tavily_key():
    boto3.client("ssm").put_parameter(Name="/tavily", Value="tvly-x", Type="SecureString")


def test_local_answer_skips_web(model, tavily):
    add_tavily_key()
    model.replies += [verdict("high"), "Bandai Namco Entertainment [1]."]
    status, body = call(question="Who published Elden Ring?")
    assert status == 200
    assert body["citations"] == [{"number": 1, "source": "local:elden_ring"}]
    assert not body["used_web_fallback"] and not tavily
    assert "search_query" not in body["retrieval_evaluation"]


def test_web_fallback(model, tavily):
    add_tavily_key()
    model.replies += [verdict("low", 0.1, "Celeste release date"), "2018 [4]. Bogus [99]."]
    _, body = call(question="When did Celeste release?")
    assert body["used_web_fallback"] and body["confidence"] == 0.65
    assert body["citations"] == [{"number": 4, "source": "https://example.com/c"}]
    assert json.loads(tavily[0].data)["query"] == "Celeste release date"
    assert tavily[0].get_header("Authorization") == "Bearer tvly-x"


def test_works_without_tavily_key(model, tavily):
    model.replies += [verdict("low", 0.1), "Not in my sources."]
    status, body = call(question="Celeste?")
    assert status == 200 and not tavily and not body["used_web_fallback"]
    assert any("no Tavily API key" in line for line in body["execution_trace"])


def test_tavily_failure_still_answers(model, monkeypatch):
    add_tavily_key()

    def fail(*_, **__):
        raise urllib.error.HTTPError("u", 401, "no", {}, None)
    monkeypatch.setattr(web_search.urllib.request, "urlopen", fail)
    model.replies += [verdict("low", 0.1), "Not sure."]
    status, body = call(question="Celeste?")
    assert status == 200 and "Web search failed." in body["execution_trace"]


@pytest.mark.parametrize("reply", ["no json", "{}", '{"sufficiency": "great"}', "} {", verdict("high", None)])
def test_unreadable_verdict_counts_as_low(model, reply):
    model.replies.append(reply)
    assert agent.evaluate_retrieval("q", [], [])["sufficiency"] == "low"


def test_follow_up_uses_session(model):
    model.replies += [verdict("high"), "It is an action RPG [1].", verdict("high"), "Bandai [1]."]
    _, first = call(question="What is Elden Ring?")
    _, second = call(question="Who made it?", session_id=first["session_id"])
    assert second["session_id"] == first["session_id"]
    assert second["citations"][0]["source"] == "local:elden_ring"
    assert "Assistant: It is an action RPG." in model.prompts[-1]


def test_sessions_are_separate(model):
    model.replies += [verdict("high"), "A.", verdict("high"), "B."]
    call(question="What is Elden Ring?")
    call(question="What is Hades?")
    assert "Elden Ring?" not in model.prompts[-1]


@pytest.mark.parametrize("body", [
    {}, {"question": " "}, {"question": "x" * 2001}, {"question": "q", "top_k": 0},
    {"question": "q", "top_k": True}, {"question": "q", "session_id": "nope"},
])
def test_bad_requests(body):
    assert call(**body)[0] == 400


def test_bad_json():
    assert app.handler({"body": "{"}, None)["statusCode"] == 400


# Stubber checks these requests against the real Bedrock API definition.
def test_generate_request():
    with Stubber(bedrock.client) as stub:
        stub.add_response("converse", {
            "output": {"message": {"role": "assistant", "content": [
                {"reasoningContent": {"reasoningText": {"text": "hmm"}}}, {"text": "Hi"}]}},
            "stopReason": "max_tokens",
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 1},
        }, {"modelId": "global.chat", "system": ANY, "messages": ANY,
            "inferenceConfig": {"maxTokens": 1024},
            "additionalModelRequestFields": {"thinking": {"type": "disabled"}}})
        assert bedrock.generate("s", "p") == ("Hi", True)


def test_embed_request(monkeypatch):
    monkeypatch.undo()
    raw = b'{"embedding": [0.1, 0.2]}'
    with Stubber(bedrock.client) as stub:
        stub.add_response("invoke_model", {
            "body": StreamingBody(io.BytesIO(raw), len(raw)), "contentType": "application/json",
        }, {"modelId": "embed", "body": ANY})
        assert bedrock.embed("x") == [0.1, 0.2]


@pytest.mark.parametrize("code,status", [("ThrottlingException", 429), ("AccessDeniedException", 502)])
def test_bedrock_errors(code, status):
    with Stubber(bedrock.client) as stub:
        stub.add_client_error("converse", code, "internal detail")
        got, body = call(question="Hades?")
    assert got == status and "internal detail" not in body["error"]


def test_games_file_is_valid():
    games = json.loads(game_store.GAMES_FILE.read_text(encoding="utf-8"))
    assert len({g["id"] for g in games}) == len(games)
    for game in games:
        assert game["title"] in game_store.to_document(game)


def test_client_report(model):
    model.replies += [verdict("high"), "Bandai [1]."]
    _, body = call(question="Who published Elden Ring?")
    report = udaplay.to_markdown(body)
    assert "### Answer\nBandai [1]." in report and "- [1] local:elden_ring" in report
