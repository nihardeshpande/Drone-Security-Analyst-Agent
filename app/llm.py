"""Runtime Gemini text generation for the assistant (feature 21).

The only module in app/ allowed to touch the network. Standard library only:
the deployed runtime keeps its three-pin dependency set. Every failure becomes
an LLMError with a short reason; the assistant falls back to extraction.
"""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request

from app.config import ASSISTANT

ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent"
)


class LLMError(Exception):
    """A model call failed; ``reason`` drives the assistant's degraded label."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def api_key():
    """Read the key at call time; an absent or blank value disables the model."""
    value = os.environ.get("GEMINI_API_KEY", "") or ""
    return value.strip() or None


def generate(prompt, system=None):
    """One low-temperature completion; returns text or raises LLMError."""
    key = api_key()
    if not key:
        raise LLMError("no_key")

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": ASSISTANT["temperature"],
            "maxOutputTokens": ASSISTANT["max_output_tokens"],
        },
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}

    request = urllib.request.Request(
        ENDPOINT.format(model=ASSISTANT["model"]),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            # Header, never the query string: the key is not part of the URL.
            "x-goog-api-key": key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(
            request, timeout=ASSISTANT["timeout_sec"]
        ) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        raise LLMError("quota" if exc.code == 429 else "error") from None
    except (socket.timeout, TimeoutError):
        raise LLMError("timeout") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise LLMError("timeout") from None
        raise LLMError("error") from None
    except OSError:
        raise LLMError("error") from None

    try:
        data = json.loads(body.decode("utf-8"))
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts).strip()
    except (ValueError, KeyError, IndexError, TypeError):
        raise LLMError("error") from None
    if not text:
        raise LLMError("empty")
    return text
