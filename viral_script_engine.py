"""Viral script generation, HTML scene extraction, and non-repeating topic engine."""
from __future__ import annotations

import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path

from gemini_retry import generate_content_with_fallback

ROOT = Path(__file__).resolve().parent
TOPIC_HISTORY_FILE = ROOT / "content" / "topic_history.json"

THEME_PALETTES = (
    "stoic_ice",
    "amber_gold",
    "crimson_rose",
    "emerald_sage",
    "royal_violet",
    "midnight_ember",
)

VOICE_BY_THEME = {
    "stoic_ice": "am_michael",
    "amber_gold": "bm_george",
    "crimson_rose": "af_heart",
    "emerald_sage": "am_adam",
    "royal_violet": "af_bella",
    "midnight_ember": "am_michael",
}


class _VisibleTextExtractor(HTMLParser):
    """Extract readable text segments from an HTML scene file."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"style", "script"}:
            self.skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"style", "script"} and self.skip:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            cleaned = " ".join(data.split())
            if cleaned:
                self.parts.append(cleaned)


def visible_text(source: str) -> str:
    """Return plain visible text extracted from HTML source."""
    parser = _VisibleTextExtractor()
    parser.feed(source)
    return " ".join(parser.parts)[:5000]


def _extract_class_text(source: str, class_name: str) -> str:
    pattern = rf'<([a-z0-9]+)\b[^>]*class="[^"]*\b{re.escape(class_name)}\b[^"]*"[^>]*>(.*?)</\1>'
    match = re.search(pattern, source, re.I | re.S)
    if not match:
        return ""
    raw = re.sub(r"<br\s*/?>", " ", match.group(2), flags=re.I)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return " ".join(raw.split())


def extract_scene_context(source: str, filename: str = "") -> dict[str, str]:
    """Extract structured theme, title, quote, subtext, and CTA from legacy HTML."""
    header_comment = ""
    first_comment = re.search(r"<!--(.*?)-->", source, re.S)
    if first_comment:
        header_comment = " ".join(first_comment.group(1).split())

    title_match = re.search(r"<title>(.*?)</title>", source, re.I | re.S)
    title = " ".join(title_match.group(1).split()) if title_match else filename

    theme_match = re.search(r"Theme:\s*([^|>]+)", header_comment, re.I)
    theme = theme_match.group(1).strip() if theme_match else "Mindset & Psychology"

    hook_match = re.search(r"Hook:\s*([^|>]+)", header_comment, re.I)
    hook_style = hook_match.group(1).strip() if hook_match else ""

    quote = _extract_class_text(source, "quote")
    subtext = _extract_class_text(source, "sub")
    cta = _extract_class_text(source, "cta")
    all_text = visible_text(source)

    return {
        "filename": filename,
        "title": title,
        "theme": theme,
        "hook_style": hook_style,
        "quote": quote or all_text,
        "subtext": subtext,
        "cta": cta,
        "visible_text": all_text,
    }


def infer_palette(theme_text: str, source_markup: str = "") -> str:
    """Choose a rich, high-contrast visual theme palette with safe non-black edges."""
    combined = f"{theme_text} {source_markup}".casefold()
    if any(k in combined for k in ("--rose", "#ff6b8a", "love", "heart", "grief", "letting go", "attachment")):
        return "crimson_rose"
    if any(k in combined for k in ("patience", "peace", "healing", "growth", "calm", "0a2e1e")):
        return "emerald_sage"
    if any(k in combined for k in ("stoic", "--ice", "#8ecae6", "discipline", "freedom", "clarity", "focus")):
        return "stoic_ice"
    if any(k in combined for k in ("worth", "identity", "becoming", "self", "#1a0a2e")):
        return "royal_violet"
    if any(k in combined for k in ("fear", "regret", "power", "anger", "dark")):
        return "midnight_ember"
    return "amber_gold"


def load_topic_history() -> list[dict[str, str]]:
    """Load previously produced viral topics to guarantee non-repetition."""
    if not TOPIC_HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(TOPIC_HISTORY_FILE.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_topic_history(entries: list[dict[str, str]]) -> None:
    """Persist produced topic history (capped to recent 300 entries)."""
    TOPIC_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOPIC_HISTORY_FILE.write_text(
        json.dumps(entries[-300:], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _viral_script_prompt(scene_context: dict[str, str] | None, recent_topics: list[str]) -> str:
    """Build a Gemini prompt that produces a high-retention 4-beat viral Shorts script."""
    recent_block = (
        "\nAvoid repeating these recent topics:\n- " + "\n- ".join(recent_topics[-25:])
        if recent_topics
        else ""
    )

    if scene_context:
        seed_block = (
            "Adapt and supercharge this core psychological insight into a high-retention spoken Short:\n"
            f"- Title: {scene_context['title']}\n"
            f"- Theme: {scene_context['theme']}\n"
            f"- Core Quote: {scene_context['quote']}\n"
            f"- Supporting Line: {scene_context['subtext']}\n"
            f"- Visible Text: {scene_context['visible_text']}\n"
        )
    else:
        seed_block = (
            "Create a brand-new, ultra-relatable viral Short for the Sigma Vibes channel "
            "(psychology, stoicism, emotional intelligence, boundaries, quiet confidence, "
            "or self-mastery). Pick an insight that hits hard emotionally and triggers "
            "viewer reflection, saves, and comments." + recent_block
        )

    return (
        "You are an elite YouTube Shorts & Reels viral producer for the channel 'Sigma Vibes' "
        "(dark psychology, stoicism, self-worth, emotional clarity, quiet power).\n"
        f"{seed_block}\n\n"
        "Return a single valid JSON object with EXACTLY these keys:\n"
        "{\n"
        '  "topic_slug": "short-kebab-case-id",\n'
        '  "category_pill": "2-3 WORD UPPERCASE BADGE (e.g. DARK PSYCHOLOGY, STOIC TRUTH, QUIET POWER)",\n'
        '  "hook_headline": "4-7 punchy words shown immediately at 0.00s to stop the scroll",\n'
        '  "theme_palette": "one of: stoic_ice | amber_gold | crimson_rose | emerald_sage | royal_violet | midnight_ember",\n'
        '  "beats": [\n'
        "    {\n"
        '      "on_screen_title": "2-6 impactful words",\n'
        '      "emphasis_words": ["1-2", "key words"],\n'
        '      "narration": "Spoken line for this beat (8-18 words, natural spoken cadence)"\n'
        "    }\n"
        "  ],\n"
        '  "comment_trigger": "Short on-screen comment question (6-12 words, e.g. Agree or disagree? Comment 100 if this hit)",\n'
        '  "youtube_title": "Under 58 chars, curiosity/emotion-driven, NO hashtags",\n'
        '  "youtube_description": "140-420 chars: strong 2-sentence hook + engagement question, NO hashtags here",\n'
        '  "youtube_keywords": ["6 to 9 plain search phrases, no #"],\n'
        '  "youtube_hashtags": ["#Tag1", "#Tag2", "#Tag3"],\n'
        '  "facebook_caption": "Curiosity hook line\\n\\nShort relatable context + soft question (< 85 words, no hashtags)",\n'
        '  "facebook_hashtags": ["#NicheTag1", "#NicheTag2"]\n'
        "}\n\n"
        "CRITICAL VIRAL RULES:\n"
        "1. Return EXACTLY 4 beats in `beats` totaling 45 to 68 spoken words (~16-24 seconds spoken).\n"
        "2. Beat 1 MUST start mid-thought or with a sharp pattern interrupt (e.g. 'Nobody talks about this...', "
        "'Read this twice before you...', 'The silent reason people...') so viewers freeze in 0.5s.\n"
        "3. Beat 2 builds tension/relatable pain. Beat 3 delivers the sharp psychological reframe/punchline.\n"
        "4. Beat 4 delivers a memorable closing line + seamless loop bridge back into Beat 1 AND invites comments.\n"
        "5. Never use generic spam tags (#viral, #trending, #foryou, #fyp). Never put # in youtube_title or base descriptions.\n"
        "6. Keep language raw, clear, conversational, human — never robotic or preachy."
    )


def _clean_hashtags(items: object, banned: set[str], min_count: int, max_count: int, fallback: list[str]) -> list[str]:
    tags: list[str] = []
    if isinstance(items, list):
        for item in items:
            clean = "#" + re.sub(r"[^A-Za-z0-9_]", "", str(item).lstrip("#"))[:28]
            if clean != "#" and clean.casefold() not in banned and clean.casefold() not in {t.casefold() for t in tags}:
                tags.append(clean)
            if len(tags) == max_count:
                break
    for fb in fallback:
        if len(tags) >= min_count:
            break
        if fb.casefold() not in {t.casefold() for t in tags} and fb.casefold() not in banned:
            tags.append(fb)
    return tags[:max_count]


def _normalize_viral_payload(
    raw: dict,
    scene_context: dict[str, str] | None,
    source_markup: str = "",
) -> dict:
    """Validate and normalize Gemini JSON output into a complete viral script spec."""
    if not isinstance(raw, dict):
        raise ValueError("Script payload is not a JSON object")

    raw_beats = raw.get("beats")
    if not isinstance(raw_beats, list) or len(raw_beats) < 3:
        raise ValueError("Script must contain at least 3 beats")

    beats: list[dict] = []
    for idx, beat in enumerate(raw_beats[:4]):
        if not isinstance(beat, dict):
            continue
        narration = " ".join(str(beat.get("narration", "")).split())
        title = " ".join(str(beat.get("on_screen_title", "")).split())
        emphasis = [
            " ".join(str(w).split()).strip(".,!?;:\"'")
            for w in (beat.get("emphasis_words") or [])
            if str(w).strip()
        ]
        if not narration:
            raise ValueError(f"Beat {idx + 1} missing narration")
        if not title:
            title = " ".join(narration.split()[:4])
        beats.append({
            "on_screen_title": title[:60],
            "emphasis_words": emphasis[:3],
            "narration": narration,
        })

    if len(beats) < 3:
        raise ValueError("Insufficient valid beats")

    palette = str(raw.get("theme_palette", "")).strip()
    if palette not in THEME_PALETTES:
        palette = infer_palette(scene_context["theme"] if scene_context else "", source_markup)

    category_pill = " ".join(str(raw.get("category_pill", "")).split()).upper()[:26] or "PSYCHOLOGY"
    hook_headline = " ".join(str(raw.get("hook_headline", "")).split())[:68] or beats[0]["on_screen_title"]
    comment_trigger = " ".join(str(raw.get("comment_trigger", "")).split())[:80] or "Drop '100' if this hit home."
    topic_slug = re.sub(r"[^a-z0-9-]+", "-", str(raw.get("topic_slug", "")).lower()).strip("-")[:56]
    if not topic_slug:
        topic_slug = re.sub(r"[^a-z0-9-]+", "-", hook_headline.lower()).strip("-")[:48] or "sigma-vibes-short"

    yt_title = " ".join(str(raw.get("youtube_title", "")).replace("#", "").split())
    if not yt_title:
        yt_title = hook_headline
    yt_title = yt_title[:60].rstrip(" ,;:-")

    yt_desc_base = " ".join(str(raw.get("youtube_description", "")).replace("#", "").split())
    if len(yt_desc_base) < 60:
        yt_desc_base = (
            f"{hook_headline}. {' '.join(b['narration'] for b in beats[:2])} "
            f"{comment_trigger}"
        )
    yt_desc_base = yt_desc_base[:420].strip()

    raw_keywords = raw.get("youtube_keywords") if isinstance(raw.get("youtube_keywords"), list) else []
    yt_keywords: list[str] = []
    for item in raw_keywords:
        kw = " ".join(str(item).replace("#", "").split()).strip(" ,")
        if kw and kw.casefold() not in {k.casefold() for k in yt_keywords}:
            yt_keywords.append(kw[:80])
        if len(yt_keywords) == 9:
            break
    for fb in ("psychology facts", "stoicism mindset", "self improvement shorts", "mindset shift", "emotional intelligence", "sigma vibes"):
        if len(yt_keywords) >= 6:
            break
        if fb.casefold() not in {k.casefold() for k in yt_keywords}:
            yt_keywords.append(fb)

    yt_hashtags = _clean_hashtags(
        raw.get("youtube_hashtags"),
        banned={"#shorts", "#viral", "#trending", "#foryou", "#fyp"},
        min_count=2,
        max_count=4,
        fallback=["#Psychology", "#Mindset", "#SelfGrowth"],
    )
    yt_description = f"{yt_desc_base}\n\n{' '.join(yt_hashtags + ['#Shorts'])}"

    fb_caption_raw = str(raw.get("facebook_caption", "")).strip()
    fb_lines = [" ".join(line.split()) for line in fb_caption_raw.splitlines() if line.strip()]
    fb_caption = "\n".join(fb_lines) if fb_lines else f"{hook_headline}\n\n{comment_trigger}"
    fb_words = fb_caption.split()
    if len(fb_words) > 95:
        fb_caption = " ".join(fb_words[:95])

    fb_hashtags = _clean_hashtags(
        raw.get("facebook_hashtags"),
        banned={"#viral", "#trending", "#foryou", "#shorts", "#fbreels", "#facebookreels", "#sigmavibes", "#fyp"},
        min_count=2,
        max_count=2,
        fallback=["#MindsetShift", "#PsychologyFacts"],
    )

    return {
        "topic_slug": topic_slug,
        "category_pill": category_pill,
        "hook_headline": hook_headline,
        "theme_palette": palette,
        "voice": VOICE_BY_THEME.get(palette, "am_michael"),
        "beats": beats,
        "comment_trigger": comment_trigger,
        "youtube_title": yt_title,
        "youtube_description": yt_description,
        "youtube_keywords": yt_keywords,
        "youtube_hashtags": yt_hashtags + ["#Shorts"],
        "facebook_caption": fb_caption,
        "facebook_hashtags": fb_hashtags,
    }


def deterministic_fallback_script(scene_context: dict[str, str], source_markup: str = "") -> dict:
    """Build a structured 4-beat viral script deterministically if Gemini is unavailable."""
    quote = scene_context.get("quote") or scene_context.get("visible_text") or "Protect your peace."
    subtext = scene_context.get("subtext") or "Choose yourself before burnout chooses for you."
    theme = scene_context.get("theme") or "Mindset"
    palette = infer_palette(theme, source_markup)
    clean_title = re.sub(r"^Scene\s+\d+\s*[—-]\s*", "", scene_context.get("title", "")).strip() or quote[:55]

    return _normalize_viral_payload(
        {
            "topic_slug": clean_title.lower(),
            "category_pill": theme.split("/")[0].strip().upper()[:24] or "MINDSET",
            "hook_headline": clean_title[:60],
            "theme_palette": palette,
            "beats": [
                {
                    "on_screen_title": "Read this slowly.",
                    "emphasis_words": ["slowly"],
                    "narration": f"Most people learn this way too late. {quote}",
                },
                {
                    "on_screen_title": "The real shift.",
                    "emphasis_words": ["shift"],
                    "narration": subtext,
                },
                {
                    "on_screen_title": "Your energy is sacred.",
                    "emphasis_words": ["sacred"],
                    "narration": "Stop giving permanent access to people who only value your convenience.",
                },
                {
                    "on_screen_title": "Choose yourself today.",
                    "emphasis_words": ["yourself"],
                    "narration": "Save this reminder, and notice how fast your peace comes back when you do.",
                },
            ],
            "comment_trigger": "Drop '100' in the comments if you needed this today.",
            "youtube_title": clean_title[:58],
            "youtube_description": f"{clean_title}. {quote} {subtext} Drop '100' if this hit home.",
            "youtube_keywords": ["psychology facts", "self worth", "mindset shift", "stoicism", "personal growth", "sigma vibes"],
            "youtube_hashtags": ["#Psychology", "#Mindset", "#SelfWorth"],
            "facebook_caption": f"{clean_title}\n\n{quote} {subtext}\n\nDrop '100' if you needed to hear this today.",
            "facebook_hashtags": ["#MindsetShift", "#SelfWorth"],
        },
        scene_context,
        source_markup,
    )


def generate_viral_script(
    api_key: str,
    scene_context: dict[str, str] | None = None,
    source_markup: str = "",
) -> dict:
    """Generate and validate a complete viral Short script + metadata via Gemini."""
    if not api_key:
        if scene_context:
            return deterministic_fallback_script(scene_context, source_markup)
        raise RuntimeError("Set GEMINI_API_KEY for viral script and metadata generation")

    history = load_topic_history()
    recent_topics = [entry.get("title", "") for entry in history if entry.get("title")]

    model_name = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
    fallback_model = os.environ.get("GEMINI_FALLBACK_MODEL") or "gemini-3.6-flash"
    prompt = _viral_script_prompt(scene_context, recent_topics)

    last_error: Exception | None = None
    for attempt in range(2):
        try:
            response, active_model = generate_content_with_fallback(
                api_key,
                model_name,
                fallback_model,
                prompt,
                {"response_mime_type": "application/json"},
            )
            if not response.text:
                raise RuntimeError(f"Gemini returned empty script for {active_model}")
            parsed = json.loads(response.text)
            script = _normalize_viral_payload(parsed, scene_context, source_markup)
            history.append({
                "slug": script["topic_slug"],
                "title": script["youtube_title"],
            })
            save_topic_history(history)
            return script
        except Exception as error:
            last_error = error

    if scene_context:
        print(f"WARNING: Gemini script generation fell back to deterministic mode: {last_error}")
        return deterministic_fallback_script(scene_context, source_markup)
    raise RuntimeError(f"Gemini viral script generation failed: {last_error}") from last_error
