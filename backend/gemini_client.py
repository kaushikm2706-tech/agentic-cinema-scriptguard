"""
Thin wrapper around Gemini so the rest of the app never talks to the SDK directly.

IMPORTANT: this uses the newer `google-genai` package (import path: `from google
import genai`) rather than the older, now-legacy `google-generativeai` package.
As of Aug 2026, Google AI Studio is issuing some API keys with a new "AQ." prefix
instead of the old "AIzaSy" prefix -- the older SDK doesn't authenticate these keys
correctly (401 ACCESS_TOKEN_TYPE_UNSUPPORTED), while the newer google-genai SDK
does. If your key looks like the old AIzaSy format, this SDK still works fine
with it too.

Set GEMINI_API_KEY in your environment to use the real model. Without a key,
this falls back to a deterministic mock so the rest of the app is runnable
and demoable offline.
"""
import os

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
MODEL_NAME = "gemini-3.6-flash"  # gemini-2.5-flash was deprecated -- Google's own 404 error names this as the replacement

_client = None
if GEMINI_API_KEY:
    try:
        from google import genai
        _client = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as e:
        print(f"[gemini_client] Falling back to mock mode -- could not init Gemini: {e}")
        _client = None


def call_gemini(prompt: str, system_instruction: str = "") -> str:
    """Send a prompt to Gemini; falls back to a mock response if no API key is set."""
    if _client is not None:
        full_prompt = f"{system_instruction}\n\n{prompt}" if system_instruction else prompt
        response = _client.models.generate_content(model=MODEL_NAME, contents=full_prompt)
        return response.text

    # --- Mock fallback (no GEMINI_API_KEY set, or client failed to init) ---
    return (
        f"[MOCK GEMINI OUTPUT -- set GEMINI_API_KEY for real generation]\n"
        f"Scene drafted in response to: {prompt[:200]}"
    )
