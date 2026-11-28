"""Runtime settings from environment variables (not the YAML config)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=None)

    env: Literal["local", "dev", "test", "prod"] = "local"
    config_dir: Path = Path("config")
    log_level: str = "INFO"
    git_sha: str = "unknown"
    # Allows `${VAR}` placeholders without a value to be replaced by a dummy (CLI validation in CI only).
    allow_missing_env: bool = False

    @property
    def is_local(self) -> bool:
        return self.env == "local"
