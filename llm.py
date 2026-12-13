"""AI 호출 — Streamlit secrets에 있는 키로 Claude 또는 Gemini를 쓴다.

.streamlit/secrets.toml (또는 Streamlit Cloud > App settings > Secrets) 예시:
    ANTHROPIC_API_KEY = "sk-ant-..."      # Claude를 쓸 때
    GEMINI_API_KEY = "AIza..."            # Gemini를 쓸 때
    # 둘 다 있으면 LLM_PROVIDER = "claude" 또는 "gemini" 로 고른다 (없으면 claude 우선)
    # 모델을 바꾸고 싶을 때만: CLAUDE_MODEL = "...", GEMINI_MODEL = "..."
"""
from __future__ import annotations

import json
import re

DEFAULT_MODELS = {"claude": "claude-sonnet-5-5", "gemini": "gemini-3.6-flash"}


def _secret(secrets, key):
    try:
        v = secrets.get(key)
    except Exception:
        v = None
    return v or None


def provider_info(secrets) -> tuple[str | None, str | None]:
    """(provider, model). 키가 없으면 (None, None)."""
    has = {"claude": _secret(secrets, "ANTHROPIC_API_KEY"), "gemini": _secret(secrets, "GEMINI_API_KEY")}
    want = (_secret(secrets, "LLM_PROVIDER") or "").lower()
    if want in has and has[want]:
        p = want
    else:
        p = next((k for k in ("claude", "gemini") if has[k]), None)
    if p is None:
        return None, None
    model = _secret(secrets, "CLAUDE_MODEL" if p == "claude" else "GEMINI_MODEL") or DEFAULT_MODELS[p]
    return p, model


# 넉넉하게: Sonnet 5.5는 답하기 전에 '생각'(끌 수 없음)을 하고, 그 분량도 이 한도에 포함된다.
# 한국어 대본 전체를 다시 쓰는 단계도 있어서 16K로는 끊겼음. (Sonnet 5.5 최대 출력 128K)
MAX_TOKENS = 64000


def call(secrets, system: str, user: str, json_mode: bool = False, max_tokens: int = MAX_TOKENS) -> str:
    provider, model = provider_info(secrets)
    if provider is None:
        raise RuntimeError("AI 키가 없어요. Streamlit Secrets에 ANTHROPIC_API_KEY 또는 GEMINI_API_KEY를 넣어 주세요.")
    if provider == "claude":
        import anthropic
        client = anthropic.Anthropic(api_key=_secret(secrets, "ANTHROPIC_API_KEY"))
        with client.messages.stream(model=model, max_tokens=max_tokens, system=system,
                                    messages=[{"role": "user", "content": user}]) as stream:
            msg = stream.get_final_message()
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        if msg.stop_reason == "max_tokens":
            raise RuntimeError(f"AI 답이 최대 길이({max_tokens:,} 토큰)를 넘어서 중간에 끊겼어요.")
        return text
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=_secret(secrets, "GEMINI_API_KEY"))
    cfg = types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens,
                                      response_mime_type="application/json" if json_mode else None)
    resp = client.models.generate_content(model=model, contents=user, config=cfg)
    return resp.text or ""


def parse_json(text: str) -> dict:
    """AI 답에서 JSON만 꺼낸다 (```json 블록이나 앞뒤 설명이 붙어 와도)."""
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    raw = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(raw)
