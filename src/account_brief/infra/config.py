from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    google_api_key: str
    orchestrator_model: str = "gemini-3.1-pro-preview"
    researcher_model: str = "gemini-2.5-flash"
    search_model: str = "gemini-2.5-flash"
    runs_dir: Path = Path("runs")
    recursion_limit: int = 150
    max_search_results: int = 8
    max_page_chars: int = 8000
    max_tool_chars: int = 6000
    http_timeout: float = 15.0
    contact_model_timeout: float = 60.0

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError("GOOGLE_API_KEY is not set (add it to .env or the environment).")
        defaults = cls(google_api_key=key)
        contact_model_timeout = float(os.getenv("CONTACT_MODEL_TIMEOUT", defaults.contact_model_timeout))
        if not math.isfinite(contact_model_timeout) or contact_model_timeout <= 0:
            raise ValueError("CONTACT_MODEL_TIMEOUT must be a positive number of seconds.")
        return cls(
            google_api_key=key,
            orchestrator_model=os.getenv("ORCHESTRATOR_MODEL", defaults.orchestrator_model),
            researcher_model=os.getenv("RESEARCHER_MODEL", defaults.researcher_model),
            search_model=os.getenv("SEARCH_MODEL", defaults.search_model),
            runs_dir=Path(os.getenv("RUNS_DIR", str(defaults.runs_dir))),
            recursion_limit=int(os.getenv("RECURSION_LIMIT", defaults.recursion_limit)),
            max_search_results=int(os.getenv("MAX_SEARCH_RESULTS", defaults.max_search_results)),
            max_page_chars=int(os.getenv("MAX_PAGE_CHARS", defaults.max_page_chars)),
            max_tool_chars=int(os.getenv("MAX_TOOL_CHARS", defaults.max_tool_chars)),
            http_timeout=float(os.getenv("HTTP_TIMEOUT", defaults.http_timeout)),
            contact_model_timeout=contact_model_timeout,
        )
