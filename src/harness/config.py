"""Shared configuration, environment loading, and harness variant definitions."""

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any, Dict, List
import yaml


VALID_PROMPT_STYLES = ("baseline", "strict_policy")
VALID_TOOL_FORMATS = ("native", "json_text")


@dataclass(frozen=True)
class HarnessVariant:
    """Switchable harness settings tagged onto every task trace and metric row."""

    name: str
    prompt_style: str = "baseline"
    tool_format: str = "native"
    max_retries: int = 0

    def __post_init__(self) -> None:
        if self.prompt_style not in VALID_PROMPT_STYLES:
            raise ValueError(f"Unsupported prompt_style: {self.prompt_style!r}")
        if self.tool_format not in VALID_TOOL_FORMATS:
            raise ValueError(f"Unsupported tool_format: {self.tool_format!r}")
        if self.max_retries < 0:
            raise ValueError(f"max_retries must be >= 0, got {self.max_retries}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "prompt_style": self.prompt_style,
            "tool_format": self.tool_format,
            "max_retries": self.max_retries,
        }


def load_local_env(env_file: str = ".env") -> None:
    """Load simple KEY=VALUE entries from .env without overriding existing env vars."""
    env_path = Path(env_file)
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
            value = value[1:-1]
        os.environ[key] = value


def load_yaml_config(path: str) -> Dict[str, Any]:
    """Load a YAML config file, returning an empty dict if missing."""
    cfg_path = Path(path)
    if not cfg_path.is_file():
        return {}
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def resolve_harness_variants(
    config_path: str = "configs/harnesses.yaml",
    variant_names: List[str] | None = None,
    prompt_style: str | None = None,
    tool_format: str | None = None,
    max_retries: int | None = None,
) -> List[HarnessVariant]:
    """Resolve preset variants from YAML and apply explicit CLI flag overrides."""
    raw = load_yaml_config(config_path).get("variants", {})
    if variant_names:
        selected = []
        for name in variant_names:
            if name not in raw:
                raise ValueError(f"Unknown harness variant {name!r} in {config_path}")
            spec = raw[name]
            selected.append(
                HarnessVariant(
                    name=name,
                    prompt_style=prompt_style or spec.get("prompt_style", "baseline"),
                    tool_format=tool_format or spec.get("tool_format", "native"),
                    max_retries=max_retries if max_retries is not None else int(spec.get("max_retries", 0)),
                )
            )
        return selected

    p_style = prompt_style or "baseline"
    t_format = tool_format or "native"
    retries = max_retries if max_retries is not None else 0
    return [HarnessVariant(name=f"{p_style}-{t_format}-r{retries}", prompt_style=p_style, tool_format=t_format, max_retries=retries)]


def find_latest_run_file(results_dir: str = "results", *, prefer_live: bool = True) -> Path:
    """Return the newest completed live (or mock fallback) run artifact in results/."""
    base = Path(results_dir)

    def _newest(pattern: str) -> Path | None:
        files = [p for p in base.glob(pattern) if not p.name.endswith(".partial.json")]
        return max(files, key=lambda p: (p.stat().st_mtime, p.name)) if files else None

    if prefer_live and (newest := _newest("ollama_live_*.json")) is not None:
        return newest
    if (newest := _newest("deterministic_mock_*.json")) is not None:
        return newest
    raise SystemExit(f"No run artifacts found in {results_dir}/.")

