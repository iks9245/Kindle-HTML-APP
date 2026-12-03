import json
import os
import time

# Default budget for how much of an article's text is fed to the model. Long-form
# categories use a larger one (see conf["longform_source_chars"]).
MAX_SOURCE_CHARS = 6000


def _clip_source(text: str, limit: int) -> str:
    """Trim article text to ``limit`` chars, keeping both ends for long pieces.

    A plain ``text[:limit]`` makes long essays get summarized from their opening
    alone, missing the thesis and conclusion. When the text is over budget we
    keep the first ~65% and the last ~35% with an elision marker between, so the
    model sees where the piece lands, not just where it starts.
    """
    if limit <= 0 or len(text) <= limit:
        return text
    head = int(limit * 0.65)
    tail = limit - head
    return text[:head].rstrip() + "\n\n[…]\n\n" + text[-tail:].lstrip()

_RETRY_ATTEMPTS = 4
_RETRY_BASE_DELAY = 20  # seconds; doubles each retry to ride out rate limits

_gemini_client = None
_openai_client = None


def _call_with_retry(fn):
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            return fn()
        except Exception:
            if attempt == _RETRY_ATTEMPTS - 1:
                raise
            time.sleep(_RETRY_BASE_DELAY * (2**attempt))


def _get_gemini_client():
    global _gemini_client
    if _gemini_client is None:
        from google import genai

        _gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _gemini_client


def _get_openai_client(base_url: str | None):
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI

        _openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"], base_url=base_url or None)
    return _openai_client


def _build_prompt(
    title: str,
    text: str,
    language: str,
    secondary_language: str | None = None,
    long_form: bool = False,
    source_chars: int = MAX_SOURCE_CHARS,
) -> str:
    text = _clip_source(text, source_chars)
    secondary_key = ""
    if secondary_language:
        secondary_key = (
            f'- "summary_secondary": the same summary written in {secondary_language} '
            "(same 2-4 sentence length and format), as one string using \\n for line "
            "breaks.\n"
        )
    # Nudge the summary toward what matters for the kind of piece it is.
    if long_form:
        angle = (
            "This is a long-form essay: center the summary on its main argument, the "
            "key steps of its reasoning, and where it lands — not just the opening. "
        )
    else:
        angle = (
            "Lead with the concrete news: who/what/when/where and why it matters. "
        )
    keys_word = "three keys" if secondary_language else "two keys"
    return (
        "Read the following article and respond with ONLY a single JSON object "
        "(no markdown code fences, no commentary before or after) with exactly "
        f"these {keys_word}:\n"
        f'- "summary": a 2-4 sentence summary in {language}, plus a couple of '
        f"key-point bullets if useful, as one string using \\n for line breaks. {angle}\n"
        f"{secondary_key}"
        '- "qa": a list of exactly 3 objects, each with "question" and "answer" '
        f"keys, both written in {language}. Each question should be something a "
        "curious reader would naturally wonder after reading the summary "
        "(background, implications, related context), and each answer should be "
        "1-3 sentences.\n\n"
        f"Title: {title}\n\nArticle:\n{text}"
    )


def _build_quiz_prompt(articles: list, language: str, num_questions: int) -> str:
    blocks = []
    for i, a in enumerate(articles, 1):
        blocks.append(f"{i}. {a['title']}\n{a['summary']}")
    joined = "\n\n".join(blocks)
    return (
        "Below are summaries of news articles a reader saw recently. Write a short "
        f"recall quiz of {num_questions} questions (or fewer if there isn't enough "
        f"material) in {language} that checks whether the reader remembers the key "
        "facts. Respond with ONLY a single JSON object (no markdown code fences, no "
        'commentary) with one key "quiz": a list of objects, each with "question" '
        f'and "answer" keys, both written in {language}. Each question should test '
        "one concrete fact or takeaway, and each answer should be 1-2 self-contained "
        f"sentences.\n\nArticles:\n{joined}"
    )


def _build_vocab_prompt(articles: list, language: str, num_cards: int) -> str:
    blocks = []
    for i, a in enumerate(articles, 1):
        block = f"{i}. {a['title']}\n{a['summary']}"
        if a.get("summary_secondary"):
            block += f"\nSecondary summary: {a['summary_secondary']}"
        blocks.append(block)
    joined = "\n\n".join(blocks)
    return (
        f"Create up to {num_cards} vocabulary flashcards from these news summaries. "
        "Pick terms and phrases that appear in the titles or summaries and are worth "
        "remembering, such as domain terms, names, or concepts. Skip trivial function "
        "words. For a Chinese-language digest, prefer English terms as they appear "
        "in the news or tech summaries when relevant. Respond with ONLY a single "
        'JSON object (no code fences or commentary) with one key "cards": a list of '
        'objects with "term" and "definition" strings. Keep the term as written and '
        f"give one short definition in {language} only. Each card can also include "
        'an optional "context" string (a short quote or phrase from the summary in '
        f'{language}) and an optional "source" string (the article title). '
        "Return fewer cards if there isn't enough material."
        f"\n\nArticles:\n{joined}"
    )


def _build_brief_prompt(articles: list, language: str) -> str:
    blocks = []
    for i, a in enumerate(articles, 1):
        blocks.append(f"{i}. [{a['source']}] {a['title']}\n{a['summary']}")
    joined = "\n\n".join(blocks)
    return (
        "You are the editor of a daily news digest. Below are today's article "
        f"summaries. Write a single editor's brief of 2-4 sentences in {language} "
        "that gives the reader the big picture — the main threads of the day and, "
        "where it's natural, how stories connect — rather than just listing them. "
        "Respond with ONLY a single JSON object (no markdown code fences, no "
        'commentary) with one key "brief" whose value is that paragraph as a plain '
        f"string.\n\nArticles:\n{joined}"
    )


def _build_deep_read_prompt(title: str, text: str, language: str, source_chars: int = MAX_SOURCE_CHARS) -> str:
    text = _clip_source(text, source_chars)
    return (
        "Read the following article and write an in-depth 'deep read' companion for a "
        f"curious reader who wants more than a quick summary, written in {language}. "
        "Respond with ONLY a single JSON object (no markdown code fences, no "
        "commentary) with these keys:\n"
        f'- "background": 2-4 sentences of context/background in {language}, as one '
        "string.\n"
        f'- "points": a list of 3-5 key takeaways, each a short sentence in {language}.\n'
        f'- "implications": 2-3 sentences in {language} on why it matters or what may '
        "follow, as one string.\n"
        f'- "glossary": a list of 2-4 objects with "term" and "definition" keys — '
        f"terms, people, or concepts from the article worth knowing — both in {language}."
        f"\n\nTitle: {title}\n\nArticle:\n{text}"
    )


_WEEKLY_MAX_ARTICLES = 60


def _build_weekly_prompt(articles: list, language: str) -> str:
    blocks = []
    for a in articles:
        date = a.get("date", "")
        blocks.append(f"- ({date}, {a['source']}) {a['title']}: {a['summary']}")
    joined = "\n".join(blocks)
    return (
        "Below are the article summaries from the past week of a daily news digest. "
        f"Write a weekly roundup in {language} that groups them into a few themes and "
        "synthesizes what happened across the week — connecting stories, not just "
        "relisting them. Respond with ONLY a single JSON object (no markdown code "
        "fences, no commentary) with these keys:\n"
        f'- "intro": 2-3 sentences in {language} framing the week.\n'
        f'- "themes": a list of 3-5 objects, each with "title" (a short theme name in '
        f'{language}) and "body" (2-4 sentences in {language} on that theme, using \\n '
        "between paragraphs if needed).\n\n"
        f"Articles:\n{joined}"
    )


def _loads_lenient(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise
        return json.loads(text[start : end + 1])


def _parse_response(raw: str) -> dict:
    data = _loads_lenient(raw)
    summary = str(data["summary"]).strip()
    summary_secondary = str(data.get("summary_secondary", "")).strip()
    qa = [
        {"question": str(item["question"]).strip(), "answer": str(item["answer"]).strip()}
        for item in data.get("qa", [])[:3]
    ]
    return {"summary": summary, "summary_secondary": summary_secondary, "qa": qa}


def _complete(prompt: str, conf: dict, openai_max_tokens: int) -> str:
    """Run one prompt through the configured provider.

    The output cap is OpenAI-only on purpose, which is why it is named for it.
    Gemini 2.5 models spend output budget on internal reasoning before emitting
    anything, so a limit sized for a non-thinking model can be swallowed whole
    by that and return nothing at all; the API's own default is safer here.
    """
    provider = conf["provider"]
    model = conf["model"]

    if provider == "gemini":
        client = _get_gemini_client()
        resp = _call_with_retry(
            lambda: client.models.generate_content(
                model=model,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
        )
        return resp.text

    if provider == "openai":
        client = _get_openai_client(conf.get("openai_base_url"))
        resp = _call_with_retry(
            lambda: client.chat.completions.create(
                model=model,
                max_tokens=openai_max_tokens,
                response_format={"type": "json_object"},
                messages=[{"role": "user", "content": prompt}],
            )
        )
        return resp.choices[0].message.content

    raise ValueError(f"Unknown provider: {provider!r} (expected 'gemini' or 'openai')")


def _source_chars(conf: dict, long_form: bool) -> int:
    key = "longform_source_chars" if long_form else "summary_source_chars"
    return int(conf.get(key, MAX_SOURCE_CHARS))


def summarize_article(title: str, text: str, conf: dict, long_form: bool = False) -> dict:
    prompt = _build_prompt(
        title,
        text,
        conf["language"],
        conf.get("secondary_language"),
        long_form=long_form,
        source_chars=_source_chars(conf, long_form),
    )
    return _parse_response(_complete(prompt, conf, openai_max_tokens=800))


def generate_quiz(articles: list, conf: dict, num_questions: int) -> list:
    prompt = _build_quiz_prompt(articles, conf["language"], num_questions)
    data = _loads_lenient(_complete(prompt, conf, openai_max_tokens=700))
    items = []
    for item in data.get("quiz", [])[:num_questions]:
        question = str(item.get("question", "")).strip()
        answer = str(item.get("answer", "")).strip()
        if question and answer:
            items.append({"question": question, "answer": answer})
    return items


def generate_vocab(articles: list, conf: dict, num_cards: int) -> list[dict]:
    if not articles or num_cards <= 0:
        return []
    prompt = _build_vocab_prompt(articles, conf["language"], num_cards)
    data = _loads_lenient(_complete(prompt, conf, openai_max_tokens=1200))
    items = data.get("cards") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []

    cards = []
    for item in items:
        if not isinstance(item, dict):
            continue
        card = {
            key: item[key].strip()
            for key in ("term", "definition", "context", "source")
            if isinstance(item.get(key), str)
        }
        if card.get("term") and card.get("definition"):
            cards.append(card)
    return cards[:num_cards]


def generate_brief(articles: list, conf: dict) -> str:
    prompt = _build_brief_prompt(articles, conf["language"])
    data = _loads_lenient(_complete(prompt, conf, openai_max_tokens=400))
    return str(data.get("brief", "")).strip()


def generate_deep_read(article: dict, conf: dict) -> dict:
    long_form = bool(article.get("long_form"))
    prompt = _build_deep_read_prompt(
        article["title"],
        article.get("full_text", ""),
        conf["language"],
        source_chars=_source_chars(conf, long_form),
    )
    data = _loads_lenient(_complete(prompt, conf, openai_max_tokens=1000))
    points = [str(p).strip() for p in data.get("points", []) if str(p).strip()]
    glossary = [
        {"term": str(g.get("term", "")).strip(), "definition": str(g.get("definition", "")).strip()}
        for g in data.get("glossary", [])
        if str(g.get("term", "")).strip() and str(g.get("definition", "")).strip()
    ]
    return {
        "background": str(data.get("background", "")).strip(),
        "points": points,
        "implications": str(data.get("implications", "")).strip(),
        "glossary": glossary,
    }


def generate_weekly_roundup(articles: list, conf: dict) -> dict:
    prompt = _build_weekly_prompt(articles[:_WEEKLY_MAX_ARTICLES], conf["language"])
    data = _loads_lenient(_complete(prompt, conf, openai_max_tokens=1500))
    themes = [
        {"title": str(t.get("title", "")).strip(), "body": str(t.get("body", "")).strip()}
        for t in data.get("themes", [])
        if str(t.get("title", "")).strip() and str(t.get("body", "")).strip()
    ]
    return {"intro": str(data.get("intro", "")).strip(), "themes": themes}
