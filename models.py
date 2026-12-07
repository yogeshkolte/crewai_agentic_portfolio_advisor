"""Which model each agent uses, read from models.jsonc.

Each agent file points here: "llm": {"python": "models.<agent file name>"}. CrewAI reads that
attribute when it loads the crew, so the model is picked at the start of every run.

Order of precedence for an agent:
  1. "agents" in models.jsonc (mix providers, one agent at a time)
  2. the provider's own "agents" entry (e.g. covered calls on gpt-5 under DeepSeek)
  3. the provider's model for the agent's tier
The provider is MODEL_PROVIDER from the environment (or .env), else "provider" in models.jsonc.
The plain-English reviews use GUARDRAIL_JUDGE_MODEL if set, else the provider's "judge".

Command line:
  uv run python models.py                 # show each agent's model and whether its key is set
  uv run python models.py use openai      # make openai the default provider
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "models.jsonc"

try:  # crewai run loads .env too; this covers scripts and the command line
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# API key each provider needs (any one of the names).
KEYS = {
    "openai": ("OPENAI_API_KEY",),
    "azure": ("AZURE_API_KEY", "OPENAI_API_KEY"),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}
# Extra package a provider needs, and how to install it.
INSTALL = {
    "anthropic": ("anthropic", 'uv add "crewai[anthropic]"'),
    "gemini": ("google.genai", 'uv add "crewai[google-genai]"'),
}
# Providers that accept `reasoning_effort` directly on the CrewAI LLM object.
_EFFORT = {"openai", "azure", "deepseek"}
# Default reasoning/thinking effort per provider and tier when models.jsonc gives a plain
# model string (no explicit `reasoning_effort`, `thinking_config`, `thinking`, or `extra_body`).
# Prevents unbounded reasoning burn across all providers (e.g., 70% on Gemini, 60% on OpenAI,
# 75-79% on DeepSeek in historical runs).
_TIER_EFFORT: dict[str, dict[str, str]] = {
    "gemini": {"fast": "low", "judge": "low", "research": "medium", "strong": "medium"},
    "openai": {"fast": "low", "judge": "minimal", "research": "medium", "strong": "medium"},
    "azure": {"fast": "low", "judge": "minimal", "research": "medium", "strong": "medium"},
    "deepseek": {"fast": "low", "judge": "minimal", "research": "low", "strong": "high"},
    # Anthropic extended thinking is off unless enabled; enable bounded thinking on strong tier only.
    "anthropic": {"fast": "none", "judge": "none", "research": "none", "strong": "medium"},
}
_GEMINI_LEVEL = {"minimal": "MINIMAL", "low": "LOW", "medium": "MEDIUM", "high": "HIGH", "max": "HIGH"}
_GEMINI_25_BUDGET = {"none": 0, "minimal": 0, "low": 1024, "medium": 4096, "high": 8192, "max": 12288}
# DeepSeek accepts only low, high, max (or extra_body={"thinking": {"type": "disabled"}} for none/minimal).
_DEEPSEEK_EFFORT = {"low": "low", "medium": "low", "high": "high", "max": "max"}
# Anthropic extended thinking token budgets (requires >= 1024 and max_tokens > budget_tokens).
_ANTHROPIC_BUDGET = {"medium": 4096, "high": 8192, "max": 12288}

_cache: dict = {}


def _config() -> dict:
    import json
    from guardrails import _strip_jsonc
    return json.loads(_strip_jsonc(CONFIG.read_text()))


def provider() -> str:
    cfg = _config()
    name = os.getenv("MODEL_PROVIDER") or cfg["provider"]
    if name not in cfg["providers"]:
        raise ValueError(f"Unknown model provider '{name}'. Choose one of: {', '.join(cfg['providers'])} "
                         f"(set in models.jsonc or MODEL_PROVIDER).")
    return name


def _as_spec(value) -> dict:
    return {"model": value} if isinstance(value, str) else dict(value)


def _apply_tier_default(s: dict, tier: str) -> dict:
    """Apply provider-specific default effort when no explicit thinking/effort setting is given."""
    prov = _provider_of(s["model"])
    has_explicit = any(k in s for k in ("reasoning_effort", "thinking_config", "thinking", "extra_body"))
    if not has_explicit and prov in _TIER_EFFORT:
        default = _TIER_EFFORT[prov].get(tier)
        if default and default != "none":
            s["reasoning_effort"] = default
    return s


def spec(agent: str) -> dict:
    """Model settings for one agent, e.g. {"model": "deepseek/deepseek-flash", "reasoning_effort": "low"}."""
    cfg, prov = _config(), provider()
    p = cfg["providers"][prov]
    tier = cfg["tiers"].get(agent)
    if agent in cfg.get("agents", {}):
        s = _as_spec(cfg["agents"][agent])
    elif agent in p.get("agents", {}):
        s = _as_spec(p["agents"][agent])
    else:
        if tier is None:
            raise ValueError(f"models.jsonc: no tier for agent '{agent}'; add it under \"tiers\".")
        s = _as_spec(p[tier])
    return _apply_tier_default(s, tier or "strong")


def judge_spec() -> dict:
    if os.getenv("GUARDRAIL_JUDGE_MODEL"):
        s = {"model": os.environ["GUARDRAIL_JUDGE_MODEL"]}
    else:
        s = _as_spec(_config()["providers"][provider()]["judge"])
    return _apply_tier_default(s, "judge")


def _provider_of(model: str) -> str:
    return model.split("/", 1)[0] if "/" in model else "openai"


def _gemini_thinking_config(model: str, effort: str | None, raw_cfg: dict | None):
    """Build google.genai.types.ThinkingConfig for Gemini 2.5+ models.

    Gemini 3+/4 models use `thinking_level` (MINIMAL/LOW/MEDIUM/HIGH); Gemini 2.5 uses `thinking_budget`.
    Explicit `thinking_config` dicts in models.jsonc are passed straight through.
    """
    from google.genai import types
    if isinstance(raw_cfg, types.ThinkingConfig):
        return raw_cfg
    if isinstance(raw_cfg, dict):
        return types.ThinkingConfig(**raw_cfg)
    if not effort:
        return None
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", model.lower())
    ver = float(m.group(1)) if m else 3.0
    key = effort.lower()
    if ver >= 3.0:
        level = "MINIMAL" if key == "none" else _GEMINI_LEVEL.get(key, "LOW")
        return types.ThinkingConfig(thinking_level=level, include_thoughts=False)
    if ver >= 2.5:
        budget = _GEMINI_25_BUDGET.get(key, 1024)
        return types.ThinkingConfig(thinking_budget=budget, include_thoughts=False)
    return None


def _anthropic_thinking_config(effort: str | None, raw_cfg: dict | None) -> dict | None:
    """Translate effort into Anthropic's `thinking` dict (None keeps extended thinking disabled)."""
    if isinstance(raw_cfg, dict):
        # Omit thinking entirely when disabled to avoid CrewAI serializing budget_tokens=None.
        return None if raw_cfg.get("type") == "disabled" else dict(raw_cfg)
    if not effort:
        return None
    budget = _ANTHROPIC_BUDGET.get(effort.lower())
    return {"type": "enabled", "budget_tokens": budget} if budget else None


def _translate_provider_params(s: dict) -> dict:
    """Translate unified `reasoning_effort` / provider thinking knobs into CrewAI LLM kwargs."""
    out = dict(s)
    prov = _provider_of(out["model"])
    effort = out.get("reasoning_effort")
    raw_tc = out.pop("thinking_config", None)
    raw_th = out.pop("thinking", None)

    if prov == "gemini":
        out.pop("reasoning_effort", None)
        tc = _gemini_thinking_config(out["model"], effort, raw_tc)
        if tc is not None:
            out["thinking_config"] = tc
    elif prov == "deepseek":
        key = str(effort).lower() if effort else None
        if key in ("none", "minimal"):
            out.pop("reasoning_effort", None)
            eb = dict(out.get("extra_body") or {})
            eb.setdefault("thinking", {"type": "disabled"})
            out["extra_body"] = eb
        elif key:
            out["reasoning_effort"] = _DEEPSEEK_EFFORT.get(key, "low")
    elif prov == "anthropic":
        out.pop("reasoning_effort", None)
        th = _anthropic_thinking_config(effort, raw_th)
        if th is not None:
            out["thinking"] = th
            # Anthropic requires max_tokens > budget_tokens when extended thinking is enabled.
            if out.get("max_tokens") is not None and out["max_tokens"] <= th.get("budget_tokens", 0):
                out["max_tokens"] = th["budget_tokens"] + 4096
    elif prov in _EFFORT:
        if str(effort).lower() == "none":
            out.pop("reasoning_effort", None)
    else:
        out.pop("reasoning_effort", None)
    return out


def make_llm(s: dict):
    """Build a CrewAI LLM, translating effort/thinking settings for every supported provider."""
    from crewai import LLM
    prov = _provider_of(s["model"])
    if prov in INSTALL:
        module, cmd = INSTALL[prov]
        try:
            __import__(module)
        except ImportError:
            raise RuntimeError(f"{s['model']} needs an extra package. Run: {cmd}") from None
    return LLM(**_translate_provider_params(s))


def missing_keys() -> list:
    """One line per provider whose API key is not set, for the models this run uses."""
    cfg = _config()
    needed: dict = {}
    for agent in cfg["tiers"]:
        needed.setdefault(_provider_of(spec(agent)["model"]), []).append(agent)
    if os.getenv("GUARDRAIL_REVIEW", "on").lower() != "off":
        needed.setdefault(_provider_of(judge_spec()["model"]), []).append("plain-English reviews")
    problems = []
    for prov, users in needed.items():
        names = KEYS.get(prov)
        if names and not any(os.getenv(n) for n in names):
            problems.append(f"{' or '.join(names)} is not set (used by: {', '.join(users)})")
    return problems


def __getattr__(agent: str):
    """models.<agent> -> that agent's LLM (built once, on first use)."""
    if agent.startswith("__"):
        raise AttributeError(agent)
    if agent not in _cache:
        _cache[agent] = make_llm(spec(agent))
    return _cache[agent]


def _describe_thinking(s: dict) -> str | None:
    """Human-readable summary of the effective reasoning/thinking setting for `models.py` CLI."""
    prov = _provider_of(s["model"])
    effort = str(s.get("reasoning_effort", "")).lower() or None
    if prov == "gemini":
        if s.get("thinking_config"):
            return f"thinking={s['thinking_config']}"
        if effort:
            lvl = "MINIMAL" if effort == "none" else _GEMINI_LEVEL.get(effort, effort.upper())
            return f"thinking={lvl}"
        return None
    if prov == "deepseek":
        if (s.get("extra_body") or {}).get("thinking", {}).get("type") == "disabled" or effort in ("none", "minimal"):
            return "thinking=disabled"
        return f"effort={_DEEPSEEK_EFFORT.get(effort, effort)}" if effort else None
    if prov == "anthropic":
        th = _anthropic_thinking_config(effort, s.get("thinking"))
        return f"thinking=budget:{th['budget_tokens']}" if th else "thinking=off"
    if prov in _EFFORT:
        return f"effort={effort}" if effort and effort != "none" else None
    return None


def _show() -> None:
    cfg = _config()
    print(f"Provider: {provider()}" + ("  (from MODEL_PROVIDER)" if os.getenv("MODEL_PROVIDER") else "  (from models.jsonc)"))
    print(f"Choices: {', '.join(cfg['providers'])}\n")
    rows = [(a, spec(a)) for a in cfg["tiers"]] + [("plain-English reviews", judge_spec())]
    for agent, s in rows:
        note = _describe_thinking(s)
        print(f"  {agent:30} {s['model']}" + (f" ({note})" if note else ""))
    problems = missing_keys()
    print("\nAPI keys: " + ("all set" if not problems else "\n  " + "\n  ".join(problems)))


def _use(name: str) -> None:
    if name not in _config()["providers"]:
        sys.exit(f"Unknown provider '{name}'. Choose one of: {', '.join(_config()['providers'])}")
    text = CONFIG.read_text()
    new, n = re.subn(r'("provider"\s*:\s*)"[^"]*"', rf'\1"{name}"', text, count=1)
    if not n:
        sys.exit('models.jsonc: "provider" line not found')
    CONFIG.write_text(new)
    print(f"Default provider is now {name}.\n")
    if os.getenv("MODEL_PROVIDER"):
        print(f"Note: MODEL_PROVIDER={os.environ['MODEL_PROVIDER']} is set and wins over models.jsonc.\n")
    _show()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) == 3 and sys.argv[1] == "use":
        _use(sys.argv[2])
    elif len(sys.argv) == 1:
        _show()
    else:
        sys.exit(__doc__)
