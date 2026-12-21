"""Run one isolated provider smoke test without starting the Telegram bot.

Credentials are supplied by the dedicated GitHub Actions environment
(newsbot-staging). Only the selected provider key is exposed to bot.py.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

PROVIDER_KEYS = {
    "gemini": ("GEMINI_API_KEY",),
    "groq": ("GROQ_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "cloudflare": ("CF_ACCOUNT_ID", "CF_API_TOKEN"),
}
ALL_PROVIDER_KEYS = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "CF_ACCOUNT_ID",
    "CF_API_TOKEN",
    "GEMINI_API_KEYS",
    "GEMINI_API_KEYS_EXTRA",
    "CEREBRAS_API_KEY",
)
EXPECTED = "NEWSBOT_PROVIDER_SMOKE_OK"
# Trùng mặc định của bot.py khi biến repo OPENROUTER_MODEL bỏ trống.
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"


def main() -> int:
    provider = os.environ.get("SMOKE_PROVIDER", "").strip().lower()
    if provider not in PROVIDER_KEYS:
        print("BLOCKED: unknown provider selection.")
        return 2

    # Fail closed if a dotenv file is present: bot.py loads BASE_DIR/.env
    # during import, and it must never reintroduce Production credentials.
    dotenv_file = Path(__file__).resolve().parent.parent / ".env"
    if dotenv_file.exists():
        print("BLOCKED: .env exists in the checkout; refusing to import bot.py.")
        return 2

    # Never inherit Telegram or production state credentials into this process.
    for name in ("TELEGRAM_BOT_TOKEN", "NEWS_CHAT_ID", "ALLOWED_USERS",
                 "NEWSBOT_STATE_TOKEN", "APPS_PROXY_KEY", "APPS_PROXY_URL"):
        os.environ.pop(name, None)

    selected = set(PROVIDER_KEYS[provider])
    supplied = {name: os.environ.get(name, "").strip() for name in selected}
    if any(not value for value in supplied.values()):
        print(f"BLOCKED: staging credentials for {provider} are not configured.")
        return 2

    for name in ALL_PROVIDER_KEYS:
        if name not in selected:
            os.environ[name] = ""

    if provider == "openrouter":
        # Workflow truyền ${{ vars.OPENROUTER_MODEL }}: biến chưa đặt ⇒ chuỗi rỗng, phải dùng mặc định.
        model = (os.environ.get("OPENROUTER_MODEL") or "").strip() or DEFAULT_OPENROUTER_MODEL
        if not model.endswith(":free"):
            print("BLOCKED: OpenRouter smoke test permits only a model ending in :free.")
            return 2

    # Keep any state access inside an ephemeral runner directory.
    with tempfile.TemporaryDirectory(prefix="newsbot-provider-smoke-") as tmp:
        os.environ["STATE_FILE"] = str(Path(tmp) / "state.json")
        os.environ["NEWSBOT_EVENT_STORE_SHADOW_DB"] = ""
        os.environ["RUN_MINUTES"] = "0"

        try:
            import bot
        except Exception as exc:
            print(f"FAIL: bot module could not be imported ({type(exc).__name__}).")
            return 1

        calls = {
            "gemini": bot._gemini_call,
            "groq": bot._groq_call,
            "openrouter": bot._openrouter_call,
            "cloudflare": bot._cf_call,
        }
        if provider == "gemini":
            # Keep the smoke test to the configured model; disable model
            # discovery and model rotation during a limited live check.
            bot._models["good"] = None
            bot._models["list"] = []
            bot._models["dead"] = set()
            bot._models["discovered"] = True
            bot.model_candidates = lambda: [bot.GEMINI_MODEL]  # type: ignore[assignment]

        try:
            result = calls[provider](
                'Return exactly this token and nothing else: NEWSBOT_PROVIDER_SMOKE_OK'
            )
        except Exception as exc:
            print(f"FAIL: {provider} request raised {type(exc).__name__}.")
            return 1

        if not isinstance(result, str) or not result.strip():
            print(f"FAIL: {provider} returned no usable text.")
            return 1

        text = result.strip()
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1].strip()
        if text != EXPECTED:
            print(f"FAIL: {provider} returned a response, but token validation failed (length={len(result)}).")
            return 1

        model_names = {
            "gemini": bot.GEMINI_MODEL,
            "groq": bot.GROQ_MODEL,
            "openrouter": bot.OPENROUTER_MODEL,
            "cloudflare": bot.CF_MODEL,
        }
        print(f"PASS: {provider} inference succeeded; model={model_names[provider]}; response validated.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
