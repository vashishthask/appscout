"""
Provider abstraction.

Groq's free tier is generous on requests but tight on tokens: roughly
30 requests/min, 6,000 tokens/min, and a daily request cap, applied per
ORGANISATION (extra API keys do not raise it). The binding constraint for
this pipeline is TPM, not cost — a single 15k-token evidence block cannot
fit in one minute's budget.

So the strategy is: small prompts, many of them, paced. See agent.batch_propose.
"""

import json
import os
import random
import re
import time
from pathlib import Path

PROVIDERS = {
    "anthropic": {
        "env": "ANTHROPIC_API_KEY",
        "model": "claude-sonnet-4-6",
        "tpm": 40_000,
        "rpm": 50,
        "rpd": 10**9,
        "chunk_chars": 60_000,
        "max_output": 8_000,
    },
    "groq": {
        "env": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "tpm": 6_000,          # free tier -- THIS is the binding limit
        "rpm": 30,
        "rpd": 14_400,
        "chunk_chars": 9_000,  # ~2.2k tokens, leaves room for system + output
        "max_output": 8_000,
    },
    "gemini": {
        "env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        # Pro models left the free tier on 2026-04-01. Flash / Flash-Lite only.
        # Model IDs churn -- confirm yours in AI Studio and override with
        # GEMINI_MODEL rather than trusting this default.
        "model": "gemini-3.5-flash",
        "tpm": 1_000_000,      # effectively unlimited for this workload
        "rpm": 10,             # <- THE binding limit on Gemini free tier
        "rpd": 250,            # Flash-Lite gives 15 RPM / 1000 RPD instead
        # 20k not 60k: one call reasoning over 200 evidence rows produces
        # shallow, repetitive candidates AND overruns the output budget.
        # At 10 RPM / 250 RPD, four focused calls cost essentially nothing.
        "chunk_chars": 20_000,
        # 3.x Flash thinks by DEFAULT and thinking consumes output tokens.
        # Left on, it can burn the whole budget before emitting any JSON.
        "no_thinking": True,
        "max_output": 32_000,
    },
    "ollama": {
        "env": None,
        "base_url": "http://localhost:11434/v1",
        "model": "qwen2.5:14b",
        "tpm": 10**9,
        "rpm": 10**9,
        "rpd": 10**9,
        "chunk_chars": 20_000,
        "max_output": 8_000,
    },
}


def pace_seconds(cfg, est_tokens_per_request):
    """Seconds to wait between requests, taking the stricter of RPM and TPM."""
    by_rpm = 60.0 / cfg["rpm"] if cfg.get("rpm") else 0.0
    by_tpm = 60.0 * est_tokens_per_request / cfg["tpm"] if cfg.get("tpm") else 0.0
    return max(by_rpm, by_tpm)


# Once a model rejects the thinking-disable params, it will reject them every
# time. Remember per model so we stop burning a wasted request per batch.
_NO_THINKING_UNSUPPORTED = set()


class TransientError(RuntimeError):
    """Provider-side failure. Evidence is untouched; rerunning is safe."""


def config(name):
    if name not in PROVIDERS:
        raise SystemExit(f"unknown provider '{name}'. options: {list(PROVIDERS)}")
    cfg = dict(PROVIDERS[name])
    cfg["name"] = name
    cfg["model"] = os.environ.get(f"{name.upper()}_MODEL", cfg["model"])
    return cfg


class TruncatedError(ValueError):
    """Response was cut off. Usually max_tokens, not a malformed model."""


def salvage_candidates(text):
    """
    Pull every COMPLETE candidate object out of a truncated array.

    A cut-off response still contains good candidates before the cut. Throwing
    the whole batch away wastes them, and on a 10 RPM budget that is expensive.
    """
    start = text.find('"candidates"')
    if start == -1:
        return []
    i = text.find("[", start)
    if i == -1:
        return []
    out, depth, obj_start, in_str, esc = [], 0, None, False, False
    for j in range(i, len(text)):
        ch = text[j]
        if esc:
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            if depth == 0:
                obj_start = j
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and obj_start is not None:
                try:
                    out.append(json.loads(text[obj_start:j + 1]))
                except json.JSONDecodeError:
                    pass
                obj_start = None
    return out


def _extract_json(text):
    """Open models often wrap JSON in prose or fences. Recover the object."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object in response")
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(text[start:], start):
        if esc:
            esc = False
            continue
        if ch == "\\":
            esc = True
        elif ch == '"':
            in_str = not in_str
        elif not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return json.loads(text[start:i + 1])
    raise TruncatedError("unterminated JSON object (response cut off)")


def list_models(cfg):
    """
    Ask the key what it can actually reach.

    Docs and blog posts go stale; this does not. Works for any
    OpenAI-compatible provider, and Gemini's native endpoint carries extra
    detail (input token limits, supported methods) so it gets special-cased.
    """
    import requests

    if cfg["name"] == "anthropic":
        r = requests.get(
            "https://api.anthropic.com/v1/models",
            headers={"x-api-key": os.environ[cfg["env"]],
                     "anthropic-version": "2023-06-01"},
            timeout=20,
        )
        r.raise_for_status()
        return [{"id": m["id"], "note": m.get("display_name", "")}
                for m in r.json()["data"]]

    if cfg["name"] == "gemini":
        key = os.environ[cfg["env"]]
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": key}, timeout=20,
        )
        r.raise_for_status()
        out = []
        for m in r.json().get("models", []):
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue                       # embeddings, TTS, etc.
            out.append({
                # strip the "models/" prefix -- the OpenAI-compatible layer
                # wants the bare id and this trips people up constantly
                "id": m["name"].removeprefix("models/"),
                "note": f"in={m.get('inputTokenLimit', '?')} "
                        f"out={m.get('outputTokenLimit', '?')}",
            })
        return out

    from openai import OpenAI
    client = OpenAI(
        api_key=os.environ.get(cfg["env"], "ollama") if cfg["env"] else "ollama",
        base_url=cfg["base_url"],
    )
    return [{"id": m.id, "note": getattr(m, "owned_by", "") or ""}
            for m in client.models.list().data]


def output_budget(cfg, n_candidates):
    """
    Room for the JSON plus whatever reasoning the model does first.

    max_tokens is a CEILING, not a charge -- unused budget costs nothing. The
    only reason to keep it low is runaway protection, and truncating a batch
    is far more expensive than a generous cap.

    When a model refuses to disable thinking, hidden reasoning competes with
    output for the same budget and there is no way to predict how much it
    wants. In that case, hand over the whole ceiling.
    """
    ceiling = cfg.get("max_output", 8_000)
    if cfg["model"] in _NO_THINKING_UNSUPPORTED or cfg.get("no_thinking"):
        return ceiling
    return min(ceiling, 1_200 * max(1, n_candidates) + 3_000)


def complete(cfg, system, user, max_tokens=2000, retries=4, debug=None):
    """One completion. Retries on rate limit and provider overload."""
    no_thinking_failed = cfg["model"] in _NO_THINKING_UNSUPPORTED
    for attempt in range(retries):
        try:
            if cfg["name"] == "anthropic":
                import anthropic
                client = anthropic.Anthropic(api_key=os.environ[cfg["env"]])
                r = client.messages.create(
                    model=cfg["model"], max_tokens=max_tokens, system=system,
                    messages=[{"role": "user", "content": user}],
                )
                return "".join(b.text for b in r.content if b.type == "text")

            # everything else is OpenAI-compatible
            from openai import OpenAI
            client = OpenAI(
                api_key=os.environ.get(cfg["env"], "ollama") if cfg["env"] else "ollama",
                base_url=cfg["base_url"],
            )
            kwargs = {}
            if cfg["name"] in ("groq", "gemini"):
                # forces syntactically valid JSON; does NOT enforce our schema
                kwargs["response_format"] = {"type": "json_object"}
            if cfg.get("no_thinking") and not no_thinking_failed:
                # Two spellings; providers accept one or the other. Sending
                # both is harmless and saves a round trip.
                kwargs["reasoning_effort"] = "none"
                kwargs["extra_body"] = {"extra_body": {"google": {
                    "thinking_config": {"thinking_budget": 0,
                                        "include_thoughts": False}}}}
            r = client.chat.completions.create(
                model=cfg["model"], max_tokens=max_tokens, temperature=0.3,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
                **kwargs,
            )
            choice = r.choices[0]
            text = choice.message.content or ""
            if debug:
                Path(debug).write_text(text or "<empty>", encoding="utf-8")
                print(f"    raw response written to {debug}")
            if choice.finish_reason == "length":
                usage = getattr(r, "usage", None)
                extra = ""
                if usage is not None:
                    # if completion_tokens is large but the text is short, the
                    # tokens went to hidden reasoning, not to output
                    ct = getattr(usage, "completion_tokens", None)
                    if ct and len(text) < ct:
                        extra = (f" ({ct} completion tokens vs {len(text)} "
                                 f"chars of text -- likely internal reasoning)")
                print(f"    output hit the {max_tokens} token cap{extra}")
            return text

        except Exception as exc:                          # noqa: BLE001
            msg = str(exc).lower()

            # model rejected the thinking-disable params -- drop them and retry
            if (not no_thinking_failed
                    and any(k in msg for k in ("reasoning_effort",
                                               "thinking_config",
                                               "thinking_budget",
                                               "extra_body"))):
                print(f"    {cfg['model']} does not support disabling "
                      f"thinking -- leaving it on for the rest of this run")
                _NO_THINKING_UNSUPPORTED.add(cfg["model"])
                no_thinking_failed = True
                continue

            # 429 / quota -- our own pacing was too fast, back off hard
            if "rate" in msg or "429" in msg or "quota" in msg:
                wait = min(60, 2 ** attempt * 5)
                print(f"    rate limited, waiting {wait}s "
                      f"(attempt {attempt + 1}/{retries})")
                time.sleep(wait)
                continue

            # 503 / 500 / overloaded -- THEIR problem, not ours. Newly
            # released models are the usual culprit. Retry with jitter so a
            # whole batched run does not stampede the same instant.
            if any(k in msg for k in
                   ("503", "500", "overload", "unavailable",
                    "high demand", "try again")):
                wait = min(45, 2 ** attempt * 4) + random.uniform(0, 3)
                print(f"    model busy (transient), waiting {wait:.0f}s "
                      f"(attempt {attempt + 1}/{retries})")
                time.sleep(wait)
                continue

            raise
    raise TransientError(
        "model unavailable after retries -- try an older model, e.g. "
        "GEMINI_MODEL=gemini-3.5-flash"
    )


def parse(text):
    return _extract_json(text)
