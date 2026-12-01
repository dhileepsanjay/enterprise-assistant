import json

import httpx
import pytest

from app import config, llm
from app.errors import AppError


def _capture(monkeypatch, status=200, content='{"ok": true}'):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, auth=headers["Authorization"], model=json["model"], max_tokens=json["max_tokens"])
        body = {"choices": [{"message": {"content": content}}]}
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    return seen


def test_openai_key_goes_to_openai(monkeypatch):
    seen = _capture(monkeypatch)
    assert llm.chat_json("sk-proj-abc", "sys", "user") == {"ok": True}
    assert seen["url"] == f"{config.OPENAI_BASE_URL}/chat/completions"
    assert seen["model"] == config.OPENAI_MODEL and seen["auth"] == "Bearer sk-proj-abc"
    assert seen["max_tokens"] == config.MODEL_MAX_TOKENS
    assert llm.model_label("sk-proj-abc") == f"openai:{config.OPENAI_MODEL}"


def test_openrouter_key_goes_to_openrouter(monkeypatch):
    seen = _capture(monkeypatch)
    llm.chat_json("sk-or-v1-abc", "sys", "user")
    assert seen["url"] == f"{config.OPENROUTER_BASE_URL}/chat/completions"
    assert seen["model"] == config.OPENROUTER_MODEL
    assert llm.model_label("sk-or-v1-abc") == f"openrouter:{config.OPENROUTER_MODEL}"


@pytest.mark.parametrize("status,code", [(401, "model_key_invalid"), (402, "model_no_credits"),
                                         (403, "model_key_forbidden"), (429, "model_rate_limited"),
                                         (503, "model_unavailable"), (418, "model_error")])
def test_status_mapping(monkeypatch, status, code):
    _capture(monkeypatch, status=status)
    with pytest.raises(AppError) as e:
        llm.chat_json("sk-or-v1-abc", "s", "u")
    assert e.value.code == code
    assert "sk-or-v1-abc" not in e.value.message


def test_non_json_output(monkeypatch):
    _capture(monkeypatch, content="not json at all")
    with pytest.raises(AppError) as e:
        llm.chat_json("sk-x", "s", "u")
    assert e.value.code == "model_bad_output"


def test_json_array_is_rejected(monkeypatch):
    _capture(monkeypatch, content=json.dumps([1, 2]))
    with pytest.raises(AppError):
        llm.chat_json("sk-x", "s", "u")


def test_fenced_json_is_accepted(monkeypatch):
    _capture(monkeypatch, content='```json\n{"route": "sql"}\n```')
    assert llm.chat_json("sk-x", "s", "u") == {"route": "sql"}


def test_provider_error_with_http_200(monkeypatch):
    def fake_post(url, headers, json, timeout):
        return httpx.Response(200, json={"error": {"message": "upstream failed", "code": 502}},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    with pytest.raises(AppError) as e:
        llm.chat_json("sk-or-v1-x", "s", "u")
    assert e.value.code == "model_unavailable"
