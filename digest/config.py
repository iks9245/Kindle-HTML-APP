import os

import yaml

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.yaml")

_DEFAULTS = {
    "language": "zh-TW",
    "secondary_language": None,
    "timezone": "UTC",
    "max_articles_per_feed": 3,
    "summary_source_chars": 6000,
    "longform_source_chars": 16000,
    "long_form_categories": ["長文", "Long Reads"],
    "archive_retention_days": 60,
    "seen_retention_days": 14,
    "quiz_questions": 4,
    "vocab_cards": 8,
    "paginate_articles": True,
    "article_page_lines": 14,
    "editor_brief": True,
    "deep_read": True,
    "weekly_roundup": True,
    "weekly_roundup_weekday": 6,
    "interests": [],
    "provider": "gemini",
    "model": "gemini-2.5-flash",
    "openai_base_url": None,
    "feeds": [],
}


def load_config(path: str | None = None) -> dict:
    path = path or DEFAULT_CONFIG_PATH
    with open(path, "r", encoding="utf-8") as f:
        conf = yaml.safe_load(f) or {}
    for key, value in _DEFAULTS.items():
        conf.setdefault(key, value)
    return conf
