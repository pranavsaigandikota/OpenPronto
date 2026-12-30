"""Developer Mode local OpenAI-compatible API (localhost-only, token-authenticated) and secret-safe trace redactor.

    python -m openpronto.phone.dev_api    # http://127.0.0.1:8766/v1, needs the phone module (FastAPI)
"""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from typing import Any

from openpronto.config import DATA_DIR
from openpronto.safety import sealed
from openpronto.safety.modes import SetupMode, mode_manager

DEV_TOKEN_FILE = DATA_DIR / "dev_api_token.json"
SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*['\"]?([A-Za-z0-9._\-]{8,})['\"]?"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{12,}\b"),
)


def redact_secrets(text: str) -> str:
    out = text or ""
    for pat in SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def get_or_create_dev_token(token_file: Path = DEV_TOKEN_FILE) -> str:
    env_tok = os.environ.get("JARVIS_DEV_TOKEN")
    if env_tok:
        return env_tok.strip()
    if token_file.is_file():
        try:
            tok = sealed.read_json(token_file).get("token", "")
            if tok:
                sealed.write_json(token_file, {"token": tok})       # one from an older version is plain text until now
                return tok
        except Exception:
            pass
    tok = secrets.token_urlsafe(24)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    sealed.write_json(token_file, {"token": tok})
    return tok


def create_dev_app():
    """Build a localhost-only FastAPI app exposing /v1/models and /v1/chat/completions."""
    from fastapi import FastAPI, Header, HTTPException
    from openpronto.tools import pc_tools

    app = FastAPI(title="OpenPronto Local Developer API", version="1.0.0")
    token = get_or_create_dev_token()

    def _auth(authorization: str | None) -> None:
        if mode_manager.mode == SetupMode.REGULATED:
            raise HTTPException(status_code=403, detail="Developer API is disabled in Locked down mode.")
        if not secrets.compare_digest((authorization or "").encode(), f"Bearer {token}".encode()):
            raise HTTPException(status_code=401, detail="Missing or invalid Bearer token.")

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": mode_manager.mode.value, "host": "127.0.0.1"}

    @app.get("/v1/models")
    def list_models(authorization: str | None = Header(default=None)):
        _auth(authorization)
        models = sorted(pc_tools.installed_models())
        return {"object": "list", "data": [{"id": m, "object": "model"} for m in models]}

    @app.post("/v1/chat/completions")
    def chat_completions(body: dict[str, Any], authorization: str | None = Header(default=None)):
        _auth(authorization)
        from openpronto.models.ollama_client import post_chat_sync
        from openpronto.config import LLM

        model = str(body.get("model") or pc_tools.chat_model())
        msgs = body.get("messages") or []
        res = post_chat_sync(
            LLM.host,
            {
                "model": model,
                "messages": msgs,
                "stream": False,
                "options": {
                    "temperature": float(body.get("temperature", 0.7)),
                    "num_ctx": pc_tools.effective_ctx(),
                    "num_predict": int(body.get("max_tokens", 260)),
                },
            },
            timeout=120,
        )
        content = ((res.get("message") or {}).get("content") or "").strip()
        return {
            "id": f"chatcmpl-{secrets.token_hex(8)}",
            "object": "chat.completion",
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        }

    return app


if __name__ == "__main__":
    import uvicorn

    print(f"OpenAI-compatible API on http://127.0.0.1:8766/v1\nAPI key, for programs on this PC only: {get_or_create_dev_token()}")
    uvicorn.run(create_dev_app(), host="127.0.0.1", port=8766, log_level="warning")
