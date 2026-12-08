"""Server-local environment identification, independent from shared application settings."""
from __future__ import annotations

import json
import os
from pathlib import Path


LOCAL_ENVIRONMENT_FILE = Path(__file__).with_name("environment.local.json")


def environment_banner_label() -> str:
    explicit = os.environ.get("NMP_ENVIRONMENT")
    if explicit is not None:
        return "Environnement de développement" if explicit.strip().lower() == "development" else ""
    try:
        if LOCAL_ENVIRONMENT_FILE.stat().st_size > 4096:
            return ""
        config = json.loads(LOCAL_ENVIRONMENT_FILE.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or config.get("environment") != "development":
            return ""
        label = config.get("label", "Environnement de développement")
        if not isinstance(label, str) or not label.strip() or len(label) > 160 or any(ord(char) < 32 for char in label):
            return ""
        return label.strip()
    except (OSError, ValueError):
        return ""
