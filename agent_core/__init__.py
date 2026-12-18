"""Anxiety Fighter deterministic core.

No Streamlit, no OpenBot, no network at import time.
"""
from __future__ import annotations

__version__ = "1.1.0"
__all__ = [
    "models", "ingest", "extract", "verify", "deadlines",
    "scoring", "exclusions", "checkpoint", "audit", "forecast", "drill",
    # the founder path, added above the audit: it reads and asks, it never decides
    "matching", "brief", "budget", "business_model", "economics", "usecases",
    "costs", "scenarios", "refresh", "advice", "followup", "founder_path",
]
