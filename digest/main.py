import hashlib
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import load_config
from .dedup import is_similar, normalize_title
from .fetch import extract_full_text, fetch_feed_entries
from .rank import score_article
from .render import (
    DEEPREAD_DIR,
    estimate_reading_minutes,
    page_exists,
    prune_old_archives,
    prune_old_article_pages,
    prune_old_companion_pages,
    render_archive_index,
    render_articles,
    render_deep_read,
    render_digest,
    render_index,
    render_quiz,
    render_stylesheet,
    render_vocab,
    render_weekly,
)
from .state import load_recent, load_seen, save_recent, save_seen
from .summarize import (
    generate_brief,
    generate_deep_read,
    generate_quiz,
    generate_vocab,
    generate_weekly_roundup,
    summarize_article,
)


def _previous_entry(recent: dict, today: str):
    """Most recent stored day strictly before `today` that has articles."""
    days = sorted(d for d, items in recent.items() if d < today and items)
    if not days:
        return None, None
    day = days[-1]
    return recent[day], day


def _week_articles(recent: dict, today: str, days: int = 7):
    """Flatten the last `days` days of stored articles, tagging each with its date."""
    try:
        today_d = datetime.strptime(today, "%Y-%m-%d").date()
    except ValueError:
        return [], ""
    start = today_d - timedelta(days=days - 1)
    out = []
    for day in sorted(recent.keys()):
        try:
            d = datetime.strptime(day, "%Y-%m-%d").date()
        except ValueError:
            continue
        if start <= d <= today_d:
            for a in recent[day]:
                out.append({**a, "date": day})
    label = f"{start.isoformat()} – {today_d.isoformat()}" if out else ""
    return out, label


def _is_long_form(category: str, conf: dict) -> bool:
    """True if a feed's category is one of the configured long-form categories."""
    c = (category or "").lower()
    return any(str(x).lower() in c for x in conf.get("long_form_categories", []))


def _warn(message: str) -> None:
    """Report a problem, annotated so GitHub Actions surfaces it on the run page.

    The job succeeds even when a feed dies or a summary fails, so plain stderr
    output scrolls past unnoticed; ``::warning::`` puts it in the run summary
    where a silently broken source is actually visible.
    """
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning::{message}")
    else:
        print(f"warning: {message}", file=sys.stderr)


def _emit_github_output(key: str, value: str) -> None:
    """Hand a value to later steps of the GitHub Actions job, if we're in one."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{key}={value}\n")


def _article_record(article: dict) -> dict:
    """The part of an article worth keeping in state.

    Everything the digest page needs to re-render the entry, minus `full_text`
    — that is already on disk as its own offline page, and keeping it here
    would bloat the state file by an order of magnitude.
    """
    return {k: v for k, v in article.items() if k != "full_text"}


def _carry_forward(stored: list, fetched: list) -> list:
    """Articles already published today that this run did not fetch again.

    Matched by URL, falling back to the normalized title for records written
    before the state file carried links.
    """
    fetched_links = {a["link"] for a in fetched if a.get("link")}
    fetched_titles = {normalize_title(a.get("title", "")) for a in fetched}
    carried = []
    for record in stored:
        link = record.get("link")
        if link:
            if link in fetched_links:
                continue
        elif normalize_title(record.get("title", "")) in fetched_titles:
            continue
        carried.append(record)
    return carried


def _by_category(records: list, conf: dict) -> dict:
    grouped: dict[str, list] = {}
    for record in records:
        grouped.setdefault(record.get("category") or "General", []).append(record)
    for items in grouped.values():
        items.sort(key=lambda a: -score_article(a, conf["interests"]))
    return grouped


def _new_feed_stat(name: str) -> dict:
    return {
        "name": name,
        "fetched": 0,  # entries the feed handed us this run
        "dup": 0,  # skipped: seen in an earlier run, or a near-duplicate title
        "no_text": 0,  # skipped: neither full text nor a feed summary to work with
        "failed": 0,  # skipped: the summarization call raised
        "blurb": 0,  # kept, but full-text extraction fell back to the feed summary
        "kept": 0,
        "error": "",  # the feed itself could not be read
    }


def _report_run(stats: list, date_str: str) -> None:
    """Per-feed accounting for the run, so a source that quietly stops
    contributing is visible in the log instead of just missing from the page."""
    print(f"digest summary for {date_str}:")
    for s in stats:
        if s["error"]:
            detail = f"feed unreadable — {s['error']}"
        else:
            detail = (
                f"{s['fetched']} fetched, {s['dup']} seen/dup, "
                f"{s['no_text']} no text, {s['failed']} summarize failed, "
                f"{s['blurb']} blurb-only"
            )
        print(f"  {s['name']:<22} {s['kept']:>2} kept  ({detail})")
    broken = [s["name"] for s in stats if s["error"]]
    print(f"  total: {sum(s['kept'] for s in stats)} article(s) from {len(stats)} feed(s)")
    if broken:
        _warn(f"{len(broken)} feed(s) could not be read: {', '.join(broken)}")


def build_digest() -> None:
    conf = load_config()
    tz = ZoneInfo(conf["timezone"])
    date_str = datetime.now(tz).strftime("%Y-%m-%d")

    # The workflow labels its commit with this date rather than calling
    # `date -u` itself: the digest is stamped in conf["timezone"], so a run in
    # the hours before midnight UTC — which is exactly when the 22:00 schedule
    # fires — would otherwise be committed under the previous day's date.
    _emit_github_output("date", date_str)

    seen = load_seen()
    run_titles: list[str] = []  # normalized titles already picked this run

    categories: dict[str, list] = {}
    stats: list[dict] = []
    for feed in conf["feeds"]:
        category = feed.get("category", "General")
        long_form = _is_long_form(category, conf)
        stat = _new_feed_stat(feed["name"])
        stats.append(stat)

        entries, feed_error = fetch_feed_entries(feed["url"], conf["max_articles_per_feed"])
        if feed_error:
            stat["error"] = feed_error
            _warn(f"feed {feed['name']!r} unreadable: {feed_error}")
            continue
        stat["fetched"] = len(entries)

        articles = []
        for entry in entries:
            title = entry.get("title", "Untitled")
            link = entry.get("link", "")

            if link in seen:
                stat["dup"] += 1
                continue
            normalized = normalize_title(title)
            if any(is_similar(normalized, t) for t in run_titles):
                stat["dup"] += 1
                continue

            fallback = entry.get("summary", "")
            try:
                text, has_full_text = extract_full_text(link, fallback)
            except Exception as exc:
                # trafilatura normally reports a bad page by returning nothing,
                # but anything it does raise would otherwise take the whole
                # digest down over one article. Fall back to the feed's own
                # summary, the same as any other failed extraction.
                _warn(f"extraction failed for {title!r} ({feed['name']}): {exc}")
                text, has_full_text = fallback, False
            if not text:
                stat["no_text"] += 1
                continue
            if not has_full_text:
                stat["blurb"] += 1
            try:
                result = summarize_article(title, text, conf, long_form=long_form)
            except Exception as exc:
                stat["failed"] += 1
                _warn(f"skipping {title!r} ({feed['name']}): {exc}")
                continue

            slug = f"{date_str}-{hashlib.sha1((link or title).encode('utf-8')).hexdigest()[:10]}"
            articles.append(
                {
                    "title": title,
                    "link": link,
                    "summary": result["summary"],
                    "summary_secondary": result.get("summary_secondary", ""),
                    "qa": result["qa"],
                    "source": feed["name"],
                    "category": category,
                    "long_form": long_form,
                    "has_full_text": has_full_text,
                    "slug": slug,
                    "full_text": text,
                    "read_minutes": estimate_reading_minutes(text),
                }
            )
            run_titles.append(normalized)
            seen[link] = date_str
            stat["kept"] += 1
        if articles:
            categories.setdefault(category, []).extend(articles)

    _report_run(stats, date_str)

    for articles in categories.values():
        articles.sort(key=lambda a: -score_article(a, conf["interests"]))

    fetched = [a for articles in categories.values() for a in articles]

    # No new articles this run — e.g. a second run the same day, after the first
    # already claimed every item via seen-state, or a genuinely quiet fetch.
    # Rendering here could overwrite existing pages with an empty
    # "no articles" page, so instead keep the last good pages
    # and only do housekeeping (prune + refresh archive index + persist state).
    # This makes re-running the workflow safe and idempotent.
    if not fetched:
        print("no new articles this run; keeping existing pages", file=sys.stderr)
        render_stylesheet()
        prune_old_archives(conf["archive_retention_days"])
        prune_old_article_pages(conf["archive_retention_days"])
        prune_old_companion_pages(conf["archive_retention_days"])
        render_archive_index(conf)
        save_seen(seen, conf["seen_retention_days"])
        save_recent(load_recent(), conf["seen_retention_days"])
        return

    recent = load_recent()

    # A re-run partway through a day has to ADD to that day, not replace it.
    # Only the articles fetched this time have full text in memory, so their
    # offline pages are the only ones rendered — the earlier batches' pages are
    # already on disk under stable, date-prefixed slugs. The digest page itself
    # is rendered from the union, so nothing published earlier today falls off
    # it. Without this, a mid-day run that found three new stories replaced a
    # nine-story page with those three.
    day_records = _carry_forward(recent.get(date_str, []), fetched)
    carried_over = len(day_records)
    day_records += [_article_record(a) for a in fetched]
    day_categories = _by_category(day_records, conf)
    if carried_over:
        print(f"  carrying {carried_over} article(s) already published today", file=sys.stderr)

    # Editor's brief: one short cross-article overview of the day, baked into
    # both today's front page and its archived copy. Written from the whole
    # day, so a re-run's brief still describes everything on the page.
    brief = ""
    if conf["editor_brief"]:
        try:
            brief = generate_brief(day_records, conf)
        except Exception as exc:
            _warn(f"editor brief failed: {exc}")

    # Deep read: pick the meatiest article of the day and generate a longer
    # companion piece on its own page. We only consider articles we actually
    # extracted full text for (a deep read of a one-line blurb is pointless),
    # and score by substance — reading time, interest matches, and a bonus for
    # long-form pieces — rather than raw character count, which favours pages
    # heavy on boilerplate over genuinely meaty ones.
    # A day keeps the deep read it was first given: a re-run adds articles to
    # the day, so replacing the companion piece with a pick from the later
    # batch would churn the page for no gain — and it saves the call.
    deep = None
    deep_article = None
    already_has_deep = page_exists(f"{DEEPREAD_DIR}/{date_str}.html")
    if fetched and conf["deep_read"] and not already_has_deep:
        candidates = [a for a in fetched if a.get("has_full_text")] or fetched

        def _deep_score(a: dict) -> float:
            return (
                a.get("read_minutes", 0)
                + 3 * score_article(a, conf["interests"])
                + (5 if a.get("long_form") else 0)
            )

        deep_article = max(candidates, key=_deep_score)
        try:
            result = generate_deep_read(deep_article, conf)
            if result["background"] or result["points"] or result["implications"] or result["glossary"]:
                deep = result
        except Exception as exc:
            _warn(f"deep read failed: {exc}")

    # The quiz and vocabulary cards review the same previous day's articles,
    # and the whole of today is stashed for tomorrow's review.
    prev_articles, prev_date = _previous_entry(recent, date_str)
    quiz_items: list = []
    if prev_articles and conf["quiz_questions"] > 0:
        try:
            quiz_items = generate_quiz(prev_articles, conf, conf["quiz_questions"])
        except Exception as exc:
            _warn(f"quiz generation failed: {exc}")
    vocab_cards: list[dict] = []
    if prev_articles and conf["vocab_cards"] > 0:
        try:
            vocab_cards = generate_vocab(prev_articles, conf, conf["vocab_cards"])
        except Exception as exc:
            _warn(f"vocab generation failed: {exc}")
    recent[date_str] = day_records

    # Weekly roundup: once a week, theme up the last 7 days from recent state.
    # Only regenerated on the roundup weekday; other days keep the last one.
    roundup = None
    week_label = ""
    if conf["weekly_roundup"] and datetime.now(tz).weekday() == conf["weekly_roundup_weekday"]:
        week_arts, week_label = _week_articles(recent, date_str)
        if week_arts:
            try:
                result = generate_weekly_roundup(week_arts, conf)
                if result["intro"] or result["themes"]:
                    roundup = result
            except Exception as exc:
                _warn(f"weekly roundup failed: {exc}")

    render_stylesheet()
    render_articles(date_str, categories, conf)

    # The companion pages have rolling copies, so rendering them with
    # nothing to show would replace a perfectly good page with the empty
    # "nothing yet" state — the same wipe the no-new-articles branch above
    # guards the digest against, and it happens whenever one LLM call fails or
    # the feature is switched off in config. Only write them when there is
    # something to write; render_index links them only if the file is there, so
    # a page that has never been generated simply isn't advertised.
    #
    # The deep read goes first because render_digest links the archived day to
    # its dated deep read page, which therefore has to exist by then.
    if deep:
        render_deep_read(deep, deep_article, conf, date_str=date_str)
    elif conf["deep_read"] and not already_has_deep:
        _warn("no deep read generated this run; keeping any existing deep read page")

    # The day's own pages show everything published today; only this run's
    # articles have full text to render offline pages from.
    render_digest(date_str, day_categories, conf, brief=brief)
    if roundup:
        render_weekly(roundup, week_label, conf, date_str=date_str)

    if quiz_items:
        render_quiz(quiz_items, prev_date, conf)
    elif conf["quiz_questions"] > 0:
        _warn("no quiz generated this run; keeping any existing quiz page")

    if vocab_cards:
        render_vocab(vocab_cards, prev_date, conf)
    elif conf["vocab_cards"] > 0:
        _warn("no vocab generated this run; keeping any existing vocab page")

    # Link to review pages only after their variants have been written.
    render_index(date_str, day_categories, conf, brief=brief)

    prune_old_archives(conf["archive_retention_days"])
    prune_old_article_pages(conf["archive_retention_days"])
    prune_old_companion_pages(conf["archive_retention_days"])
    render_archive_index(conf)
    save_seen(seen, conf["seen_retention_days"])
    save_recent(recent, conf["seen_retention_days"])


if __name__ == "__main__":
    build_digest()
