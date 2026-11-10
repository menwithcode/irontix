from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
CHAT_MODEL = os.environ.get("CHAT_MODEL", "openai/gpt-4.1-mini")


class UpstreamUnavailable(RuntimeError):
    pass


class ResponseTruncated(RuntimeError):
    pass


def chat_complete(messages: list[dict], api_key: str, model: str = CHAT_MODEL,
                   retries: int = 3, temperature: float = 0.2, max_tokens: int = 2000) -> str:
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(
        CHAT_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Title": "Gym App",
        },
        method="POST",
    )
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read()
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    if attempt < retries - 1:
                        time.sleep(5 * (attempt + 1))
                        continue
                    raise UpstreamUnavailable(
                        f"chat model returned a malformed response: {raw[:500]!r}")
                choices = data.get("choices")
                if not choices:
                    detail = json.dumps(data)[:500]
                    if attempt < retries - 1:
                        time.sleep(5 * (attempt + 1))
                        continue
                    raise UpstreamUnavailable(f"chat model returned no choices: {detail}")
                choice = choices[0]
                message = choice.get("message") or {}
                content = message.get("content")
                if choice.get("finish_reason") == "length":
                    if attempt < retries - 1:
                        time.sleep(2)
                        continue
                    raise ResponseTruncated(
                        f"chat model hit max_tokens ({max_tokens}) without finishing — "
                        f"likely a repetition loop, not a valid answer"
                    )
                if not content:
                    detail = json.dumps(data)[:500]
                    raise UpstreamUnavailable(f"chat model returned empty content: {detail}")
                return content
        except urllib.error.HTTPError as e:
            retryable = e.code == 429 or e.code >= 500 or e.code in (401, 403)
            if retryable and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            detail = e.read().decode(errors="replace")
            if retryable:
                raise UpstreamUnavailable(f"chat model failed: {e.code} {detail[:300]}") from e
            raise RuntimeError(f"chat_complete failed: {e.code} {detail[:300]}") from e
        except (TimeoutError, urllib.error.URLError) as e:
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise UpstreamUnavailable(f"chat model unreachable: {e}") from e
    raise UpstreamUnavailable("chat_complete: exhausted retries")
