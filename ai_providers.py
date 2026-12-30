import json
import os
import re
import sys
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()


def log(msg: str) -> None:
    print(f"[client-finder:ai] {msg}", file=sys.stderr, flush=True)


def get_provider_configs() -> dict[str, dict[str, Any]]:
    return {
        "openrouter": {
            "name": "openrouter",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": os.environ.get("OPENROUTER_API_KEY", "").strip(),
            "model": os.environ.get("OPENROUTER_MODEL", "openrouter/free").strip(),
            "extra_headers": {
                "HTTP-Referer": "https://github.com/client-finder-lts",
                "X-Title": "Client finder 2.0 LTS",
            },
        },
        "gemini": {
            "name": "gemini",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "api_key": (
                os.environ.get("GEMINI_API_KEY", "").strip()
                or os.environ.get("GOOGLE_API_KEY", "").strip()
            ),
            "model": os.environ.get("GEMINI_MODEL", "gemini-3-flash").strip(),
            "extra_headers": {},
        },
        "bytez": {
            "name": "bytez",
            "base_url": "https://api.bytez.com/models/v2/openai/v1",
            "api_key": os.environ.get("BYTEZ_API_KEY", "").strip(),
            "model": os.environ.get("BYTEZ_MODEL", "Qwen/Qwen2.5-7B-Instruct").strip(),
            "extra_headers": (
                {"provider-key": os.environ["BYTEZ_PROVIDER_KEY"].strip()}
                if os.environ.get("BYTEZ_PROVIDER_KEY", "").strip()
                else {}
            ),
        },
        "grok": {
            "name": "grok",
            "base_url": "https://api.x.ai/v1",
            "api_key": os.environ.get("XAI_API_KEY", "").strip(),
            "model": os.environ.get("XAI_MODEL", "grok-4.7").strip(),
            "extra_headers": {},
        },
        "custom": {
            "name": "custom",
            "base_url": os.environ.get("CUSTOM_AI_URL", "").strip().rstrip("/"),
            "api_key": os.environ.get("CUSTOM_AI_KEY", "").strip(),
            "model": os.environ.get("CUSTOM_AI_MODEL", "").strip(),
            "extra_headers": {},
        },
        "ollama": {
            "name": "ollama",
            "base_url": os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/v1").strip().rstrip("/"),
            "api_key": "ollama",
            "model": os.environ.get("OLLAMA_MODEL", "llama3.2").strip(),
            "enabled": os.environ.get("OLLAMA_ENABLED", "0").strip() == "1",
            "extra_headers": {},
        },
    }


def _is_usable(cfg: dict[str, Any]) -> bool:
    name = cfg["name"]
    if name == "custom":
        return bool(cfg["base_url"] and cfg["model"])
    if name == "ollama":
        return bool(cfg.get("enabled"))
    return bool(cfg["api_key"])


def list_configured_providers() -> list[dict[str, Any]]:
    return [
        {
            "provider": name,
            "configured": _is_usable(cfg),
            "base_url": cfg["base_url"] or "(not set)",
            "model": cfg["model"] or "(not set)",
        }
        for name, cfg in get_provider_configs().items()
    ]


def _provider_order(preferred: str | None = None) -> list[dict[str, Any]]:
    configs = get_provider_configs()
    pref = (preferred or os.environ.get("AI_PROVIDER", "auto")).strip().lower()
    priority = ["openrouter", "gemini", "bytez", "grok", "custom", "ollama"]
    ordered = ([pref] if pref and pref != "auto" and pref in configs else []) + [
        n for n in priority if n != pref
    ]
    return [configs[n] for n in ordered if _is_usable(configs[n])]


def chat_completion(
    messages: list[dict[str, str]],
    provider: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1200,
    timeout: float = 45.0,
) -> dict[str, Any]:
    candidates = _provider_order(provider)
    if not candidates:
        raise RuntimeError(
            "No AI provider configured. Add a key in .env "
            "(OPENROUTER_API_KEY, GEMINI_API_KEY, BYTEZ_API_KEY, XAI_API_KEY), "
            "CUSTOM_AI_URL + CUSTOM_AI_MODEL, or OLLAMA_ENABLED=1."
        )

    errors: list[str] = []
    for cfg in candidates:
        url = f"{cfg['base_url'].rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json", **cfg.get("extra_headers", {})}
        if cfg.get("api_key"):
            headers["Authorization"] = f"Bearer {cfg['api_key']}"
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240].replace(chr(10), ' ')}")
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            return {
                "provider": cfg["name"],
                "model": data.get("model", cfg["model"]),
                "content": (content or "").strip(),
                "errors_before_success": errors,
            }
        except Exception as e:
            msg = f"{cfg['name']} ({cfg['model']}): {e}"
            log(f"Provider failed, trying fallback -> {msg}")
            errors.append(msg)

    raise RuntimeError("All AI providers failed:\n" + "\n".join(errors))


def extract_json(text: str) -> Any:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError(f"Could not parse JSON from model output: {text[:300]}")
