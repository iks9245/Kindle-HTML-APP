"""Shared fixtures.

The pipeline fetches feeds, calls an LLM and writes a static site, so the tests
drive it against a temporary docs/ tree with both network-facing pieces stubbed.
Everything here is offline and touches nothing in the real repository.
"""
import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from digest import config, main, render, state  # noqa: E402

_FEED_XML = '<?xml version="1.0"?><rss version="2.0"><channel><title>{name}</title>{items}</channel></rss>'
_ITEM_XML = "<item><title>{title}</title><link>{link}</link><description>blurb</description></item>"

# Numbered paragraphs so a test can tell which one landed on which page.
ARTICLE_PARAGRAPHS = [f"第{i}段落。" + "字" * 60 for i in range(1, 41)]
ARTICLE_TEXT = "\n\n".join(ARTICLE_PARAGRAPHS)

# An ASCII-only variant. Feed content is whatever the sources publish, quite
# separately from the UI language, so a test that wants to prove no Chinese
# *furniture* leaks into an English page needs content that carries none.
ARTICLE_PARAGRAPHS_ASCII = [f"Paragraph {i}. " + "word " * 60 for i in range(1, 41)]
ARTICLE_TEXT_ASCII = "\n\n".join(ARTICLE_PARAGRAPHS_ASCII)


def write_feed(path, items, name="Test Feed"):
    """Write an RSS file. `items` is an iterable of (title, link)."""
    body = "".join(_ITEM_XML.format(title=t, link=link) for t, link in items)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_FEED_XML.format(name=name, items=body))
    return path


class Site:
    """A temporary docs/ tree plus the knobs to drive build_digest() over it."""

    def __init__(self, root, monkeypatch):
        self.root = root
        self.docs = os.path.join(root, "docs")
        self.feed_path = os.path.join(root, "feed.xml")
        self.config_path = os.path.join(root, "config.yaml")
        self._mp = monkeypatch
        self.today = date(2026, 9, 13)  # a Sunday, so the weekly roundup fires
        # Set instead of `today` to pin an exact UTC instant, for the cases
        # where the UTC date and the configured timezone's date disagree.
        self.now_utc = None
        # Names of LLM steps that should raise on the next run: any of
        # "summary", "brief", "deep", "quiz", "vocab", "weekly".
        self.fail = set()
        self.deep_n = 0
        self.day_n = 0
        self.ascii_content = False
        self.category = "科技 Tech"
        self._overrides = {}

    # -- setup ---------------------------------------------------------------

    def install(self):
        os.makedirs(self.docs, exist_ok=True)
        self.configure()
        write_feed(self.feed_path, self._items())

        mp = self._mp
        mp.setattr(render, "DOCS_DIR", self.docs)
        state_dir = os.path.join(self.root, ".digest-state")
        mp.setattr(state, "_STATE_DIR", state_dir)
        mp.setattr(state, "STATE_PATH", os.path.join(state_dir, "seen.json"))
        mp.setattr(state, "RECENT_PATH", os.path.join(state_dir, "recent.json"))
        mp.setattr(config, "DEFAULT_CONFIG_PATH", self.config_path)

        mp.setattr(main, "extract_full_text", self._extract)
        mp.setattr(main, "summarize_article", self._summary)
        mp.setattr(main, "generate_brief", self._brief)
        mp.setattr(main, "generate_deep_read", self._deep)
        mp.setattr(main, "generate_quiz", self._quiz)
        mp.setattr(main, "generate_vocab", self._vocab)
        mp.setattr(main, "generate_weekly_roundup", self._weekly)
        mp.setattr(main, "datetime", self._clock())

        # Keep retention on the test's clock too, so historical test runs
        # don't prune the state or pages they just wrote.
        class FakeDate(date):
            @classmethod
            def today(cls):
                return self.now_utc.date() if self.now_utc is not None else self.today

        mp.setattr(state, "date", FakeDate)
        mp.setattr(render, "date", FakeDate)

    def configure(self, **overrides):
        """Rewrite config.yaml. Keys given here override the defaults below."""
        self._overrides.update(overrides)
        conf = {
            "language": "zh-TW",
            "timezone": "Asia/Taipei",
            "max_articles_per_feed": 3,
            "quiz_questions": 2,
            "deep_read": "true",
            "weekly_roundup": "true",
            "weekly_roundup_weekday": 6,
            "archive_retention_days": 60,
            "seen_retention_days": 14,
            "article_page_lines": 14,
        }
        conf.update(self._overrides)
        lines = [f"{k}: {v}" for k, v in conf.items()]
        lines += ["feeds:", "  - name: Test Feed", f"    url: {self.feed_path}",
                  f"    category: {self.category}"]
        with open(self.config_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def _clock(self):
        site = self

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                if site.now_utc is not None:
                    return site.now_utc.astimezone(tz) if tz else site.now_utc
                d = site.today
                return datetime(d.year, d.month, d.day, 8, 0, tzinfo=tz)

        return FakeDatetime

    # -- stubs ---------------------------------------------------------------

    def _fail_if(self, step):
        if step in self.fail:
            raise RuntimeError(f"stubbed {step} failure (429 rate limit)")

    def _extract(self, url, fallback=""):
        return (ARTICLE_TEXT_ASCII if self.ascii_content else ARTICLE_TEXT), True

    def _summary(self, title, text, conf, long_form=False):
        self._fail_if("summary")
        tail = "summary" if self.ascii_content else "摘要"
        return {"summary": f"{title} {tail}", "summary_secondary": "",
                "qa": [{"question": "q", "answer": "a"}]}

    def _brief(self, articles, conf):
        self._fail_if("brief")
        return "Today in brief" if self.ascii_content else "今日導讀"

    def _deep(self, article, conf):
        self._fail_if("deep")
        self.deep_n += 1
        if self.ascii_content:
            return {"background": f"Context #{self.deep_n}", "points": ["Point"],
                    "implications": "Impact",
                    "glossary": [{"term": "Term", "definition": "Definition"}]}
        return {"background": f"脈絡 #{self.deep_n}", "points": ["重點"],
                "implications": "影響", "glossary": [{"term": "詞", "definition": "解釋"}]}

    def _quiz(self, articles, conf, num_questions):
        self._fail_if("quiz")
        return [{"question": "Q1", "answer": "A1"}]

    def _vocab(self, articles, conf, num_cards):
        self._fail_if("vocab")
        definition = "A planet outside the solar system." if self.ascii_content else "太陽系以外的行星。"
        return [{
            "term": "Exoplanet",
            "definition": definition,
            "context": "another exoplanet" if self.ascii_content else "新的系外行星",
            "source": articles[0]["title"],
        }]

    def _weekly(self, articles, conf):
        self._fail_if("weekly")
        if self.ascii_content:
            return {"intro": "The week", "themes": [{"title": "Theme", "body": "Body"}]}
        return {"intro": "本週導言", "themes": [{"title": "主題", "body": "內容"}]}

    # -- driving -------------------------------------------------------------

    def run(self, on=None, fresh_articles=True):
        """Run one build. `on` sets the date; articles are new unless told otherwise."""
        if on is not None:
            self.today = on
            self.now_utc = None
        if fresh_articles:
            self.day_n += 1
            write_feed(self.feed_path, self._items())
        main.build_digest()

    def run_at_utc(self, moment, fresh_articles=True):
        """Run with the clock at an exact UTC instant."""
        self.now_utc = moment
        self.run(fresh_articles=fresh_articles)

    # Headlines have to be unlike each other: near-duplicate titles are
    # deliberately collapsed within a run, which would otherwise silently
    # reduce how many articles a fixture produces.
    _HEADLINES = [
        "太空望遠鏡發現新的系外行星",
        "央行宣布維持基準利率不變",
        "研究團隊提出新的半導體製程",
    ]
    _HEADLINES_ASCII = [
        "Space telescope finds another exoplanet",
        "Central bank holds its benchmark rate",
        "Researchers propose a new chip process",
    ]

    def use_ascii_content(self):
        """Make every piece of *content* ASCII: feed titles, body text, category.

        Content language is whatever the sources publish and the model writes,
        quite separately from the UI language. A test proving no Chinese
        furniture leaks into an English page needs content carrying none, so
        any CJK left on the page can only have come from the string table.
        """
        self.ascii_content = True
        self.category = "Tech"
        self.configure()
        write_feed(self.feed_path, self._items())

    def _items(self):
        headlines = self._HEADLINES_ASCII if self.ascii_content else self._HEADLINES
        return [
            (f"{h} ({self.day_n})", f"http://example.com/{self.day_n}-{i}")
            for i, h in enumerate(headlines)
        ]

    # -- inspection ----------------------------------------------------------

    def path(self, *parts):
        return os.path.join(self.docs, *parts)

    def exists(self, *parts):
        return os.path.exists(self.path(*parts))

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8") as f:
            return f.read()

    def listdir(self, *parts):
        p = self.path(*parts)
        return sorted(os.listdir(p)) if os.path.isdir(p) else []


@pytest.fixture
def site(tmp_path, monkeypatch):
    s = Site(str(tmp_path), monkeypatch)
    s.install()
    return s
