"""Configuration management for TaskPilot."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
OUTPUTS_DIR = BASE_DIR / "outputs"
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

# Load .env from project root (if present)
load_dotenv(BASE_DIR / ".env", override=False)


class Settings:
    """Application settings loaded from environment / .env."""

    @property
    def gemini_api_key(self) -> str:
        env_file = BASE_DIR / ".env"
        if env_file.exists():
            file_vals = dotenv_values(env_file)
            file_key = str(file_vals.get("GEMINI_API_KEY") or "").strip()
            if file_key:
                return file_key
        return os.getenv("GEMINI_API_KEY", "").strip()

    @property
    def gemini_model(self) -> str:
        return os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

    @property
    def max_steps(self) -> int:
        raw = os.getenv("MAX_STEPS", "10").strip()
        try:
            val = int(raw)
        except ValueError:
            val = 10
        return max(1, min(val, 10))

    @property
    def port(self) -> int:
        raw = os.getenv("PORT", "8000").strip()
        try:
            return int(raw)
        except ValueError:
            return 8000


settings = Settings()
