"""Thin client for an OpenAI-compatible Chat Completions API (JSON mode): OpenAI or OpenRouter.

The API key is a function argument, used for one HTTP call, and never logged or put in an error.
"""

import json
import logging

import httpx

from . import config
from .errors import AppError

log = logging.getLogger(__name__)


def _strip_fences(text: str) -> str:
    """Some models wrap JSON in ```json ... ``` even in JSON mode."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


def provider_for(api_key: str) -> tuple[str, str, str]:
    """(provider name, base URL, model) for this key. OpenRouter keys start with 'sk-or-'."""
    if api_key.startswith("sk-or-"):
        return "openrouter", config.OPENROUTER_BASE_URL, config.OPENROUTER_MODEL
    return "openai", config.OPENAI_BASE_URL, config.OPENAI_MODEL


def model_label(api_key: str) -> str:
    provider, _, model = provider_for(api_key)
    return f"{provider}:{model}"


def chat_json(api_key: str, system: str, user: str) -> dict:
    _, base_url, model = provider_for(api_key)
    try:
        resp = httpx.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "temperature": 0,
                "max_tokens": config.MODEL_MAX_TOKENS,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=config.MODEL_TIMEOUT_SECONDS,
        )
    except httpx.TimeoutException:
        raise AppError(503, "model_unavailable", "The model did not respond in time. Try again.")
    except httpx.HTTPError:
        raise AppError(503, "model_unavailable", "Could not reach the model provider. Try again later.")

    # Deliberately do not include the provider's response body: it can echo part of the key.
    if resp.status_code == 401:
        raise AppError(400, "model_key_invalid", "The model API key was rejected by the model provider. Check the key in Settings.")
    if resp.status_code == 402:
        raise AppError(402, "model_no_credits", "The model provider says this key has no credits left (or not enough for this request). Add credits to the account.")
    if resp.status_code == 403:
        raise AppError(400, "model_key_forbidden", "The model API key is not allowed to use this model.")
    if resp.status_code == 429:
        raise AppError(429, "model_rate_limited", "The model provider is rate limiting this key or it has no quota left.")
    if resp.status_code >= 500:
        raise AppError(503, "model_unavailable", "The model provider is having problems. Try again later.")
    if resp.status_code != 200:
        log.warning("model returned HTTP %s", resp.status_code)
        raise AppError(502, "model_error", f"The model provider returned HTTP {resp.status_code}.")

    try:
        body = resp.json()
    except ValueError:
        raise AppError(502, "model_bad_output", "The model provider returned a response that was not JSON.")
    if isinstance(body, dict) and body.get("error") and not body.get("choices"):
        # OpenRouter reports upstream model failures as HTTP 200 with an "error" object.
        raise AppError(503, "model_unavailable", "The model provider could not complete the request. Try again.")

    try:
        content = _strip_fences(body["choices"][0]["message"]["content"])
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return data
    except (KeyError, IndexError, ValueError, TypeError):
        raise AppError(502, "model_bad_output", "The model returned output that was not valid JSON.")
