"""Groq chat transport. No game rules, world data, or stage-specific response schemas."""
import math
import os
import re
import time

import httpx

from diagnostics import redact
from model_input import InvalidModelOutput, ModelError, parse_response

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
DAILY_LIMIT = re.compile(r"per day|daily|\b[tr]pd\b", re.I)


def playtest_delay(response):
    """Only replay short cooldowns. A quota message wins over a retry header."""
    body = response.text.casefold()
    if DAILY_LIMIT.search(body) or "insufficient_quota" in body:
        return None
    hint = response.headers.get("retry-after", "").strip()
    if not re.fullmatch(r"\d+(?:\.\d+)?", hint):
        match = re.search(r"try again in (\d+(?:\.\d+)?)s\b", body)
        if not match and "per minute" not in body:
            return None
        hint = match[1] if match else "60"
    seconds = float(hint)
    return max(2, seconds + 1) if seconds <= 60 else None


def _status_message(response, stage):
    reason = "Check your key, model and quota."
    if response.status_code == 429:
        delay = playtest_delay(response)
        if DAILY_LIMIT.search(response.text):
            reason = "Groq reported a daily limit. Wait for the quota to reset."
        elif delay is not None:
            reason = f"Rate limited. Try again in about {math.ceil(delay)} seconds."
        else:
            reason = "Rate or quota limit reached. Check the provider's reset time."
    return f"Groq returned HTTP {response.status_code} during {stage}. {reason} Your save is unchanged."


def _payload(stage, messages):
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    payload = {
        "model": model,
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0 if stage in {"plan", "interpret", "reinterpret", "relevance", "assess"} else 0.7,
        "max_completion_tokens": 3000,
    }
    if model.startswith("openai/gpt-oss-"):
        payload["reasoning_effort"] = "low"
    return payload


def _request(payload, key, entry, playtest):
    retries = 2 if playtest else 0
    for attempt in range(retries + 1):
        response = httpx.post(ENDPOINT, headers={"Authorization": f"Bearer {key}"},
                              json=payload, timeout=60)
        if response.status_code != 429 or attempt == retries:
            break
        delay = playtest_delay(response)
        if delay is None:
            break
        entry.setdefault("cooldowns", []).append(delay)
        time.sleep(delay)
    entry["http_status"] = response.status_code
    entry["provider_request_id"] = response.headers.get("x-request-id")
    if response.is_error:
        entry["response_error"] = redact(response.text)
    response.raise_for_status()
    return response.json()


def _content(body, stage, entry):
    """A malformed transport envelope must never trigger a second paid interpretation."""
    if not isinstance(body, dict) or not isinstance(body.get("choices"), list) or not body["choices"]:
        raise ValueError("Missing provider choices.")
    choice = body["choices"][0]
    if not isinstance(choice, dict):
        raise ValueError("Invalid provider choice.")
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    finish = choice.get("finish_reason")
    usage = body.get("usage")
    if not isinstance(usage, dict) or any(
            type(usage[k]) is not int or usage[k] < 0
            for k in ("prompt_tokens", "completion_tokens", "total_tokens") if k in usage):
        usage = None
    # Never copy private reasoning, arbitrary message fields or response headers.
    entry["response"] = redact({
        "id": body.get("id"), "model": body.get("model"), "usage": usage,
        "choices": [{"finish_reason": finish, "content": content if isinstance(content, str) else None}],
    })
    if finish != "stop":
        raise ModelError(f"The {stage} reply did not finish. Your save is unchanged. Try again.")
    if not isinstance(content, str):
        raise ValueError("Missing provider message content.")
    return content


def call_model(stage, messages, schema, trace):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise ModelError("Add GROQ_API_KEY to your local .env file, then restart the server.")
    payload = _payload(stage, messages)
    entry = {"stage": stage, "request": redact(payload)}
    trace.setdefault("calls", []).append(entry)
    started = time.monotonic()
    try:
        body = _request(payload, key, entry, trace.get("playtest"))
        parsed = parse_response(stage, _content(body, stage, entry), schema)
        entry["parsed"] = redact(parsed.model_dump())
        return parsed
    except httpx.HTTPStatusError as exc:
        entry["error"] = {"type": type(exc).__name__, "status": exc.response.status_code}
        raise ModelError(_status_message(exc.response, stage)) from exc
    except httpx.RequestError as exc:
        entry["error"] = {"type": type(exc).__name__, "message": redact(str(exc))}
        raise ModelError(f"Could not reach Groq during {stage}. Your save is unchanged. Try again.") from exc
    except ModelError as exc:
        problem = exc.__cause__ if isinstance(exc, InvalidModelOutput) else exc
        entry["error"] = {"type": type(problem).__name__, "message": redact(str(problem))}
        raise
    except ValueError as exc:
        entry["error"] = {"type": type(exc).__name__, "message": redact(str(exc))}
        raise ModelError(f"The model returned invalid {stage} JSON. Your save is unchanged.") from exc
    finally:
        entry["duration_ms"] = round((time.monotonic() - started) * 1000)
