"""Text features that use a regular (non-live) Gemini model:

  * translate_srt(): translate a subtitle file (.srt / .vtt) cue by cue, in batches, keeping the
    timing; follows the glossary, the keep-English rule and the tone preset.
  * summarize(): a Persian (or other language) summary + key points of a transcript.

The model is a setting (default "gemini-3.8-flash"); list_models() offers the ones the key can use.
"""
import json
import os
import re

import bidi_layout
import keypool
import pronounce
from transcript import srt_cue

DEFAULT_MODEL = "gemini-3.8-flash"
LANG_NAMES = {"fa": "Persian (Farsi)", "en": "English", "ar": "Arabic", "tr": "Turkish", "ru": "Russian",
              "fr": "French", "de": "German", "es": "Spanish", "hi": "Hindi", "ur": "Urdu", "zh": "Chinese",
              "ja": "Japanese"}


def _client(key):
    from google import genai

    return genai.Client(api_key=keypool.first(key), http_options={"api_version": "v1beta"})


FALLBACKS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"]  # tried when the chosen model is overloaded


def _transient(e):
    code = getattr(e, "code", None)
    msg = str(e)
    return (code in (429, 500, 502, 503, 504) or "UNAVAILABLE" in msg or "RESOURCE_EXHAUSTED" in msg
            or "overloaded" in msg.lower() or "timed out" in msg.lower())


def _daily_quota(e):
    """429 for a per-day limit (e.g. 20 requests/day per model on the free tier), not a short burst."""
    msg = str(e)
    return getattr(e, "code", None) == 429 and ("PerDay" in msg or "per day" in msg.lower())


def generate(key, model, contents, config, log=print, cancel=None, tries=3):
    """generate_content with retries (exponential back-off) for an overloaded / rate-limited model,
    then the fallback models. `key` may hold several API keys: a key that hit its rate limit or daily
    quota is rested and the request goes on with another key straight away. Raises RuntimeError with
    a short message."""
    import time

    pool = keypool.get_pool(key)
    last = None
    for m in [model] + [f for f in FALLBACKS if f != model]:
        slept = 0
        for _ in range(tries * len(pool)):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            k = pool.pick()
            try:
                r = _client(k).models.generate_content(model=m, contents=contents, config=config)
                pool.ok(k)
                return r
            except Exception as e:
                last = e
                kind = pool.fail(k, e, log)
                if kind == "bad" and not pool.all_bad():
                    continue  # another key is valid
                if not _transient(e):
                    raise RuntimeError(f"{type(e).__name__}: {str(e)[:250]}") from None
                if kind in ("burst", "daily") and pool.wait_time() == 0:
                    continue  # another key is ready: no need to wait
                if _daily_quota(e):  # retrying is pointless until tomorrow
                    log(f"[ai] {m}: the daily quota of {'every key' if len(pool) > 1 else 'this key'} is used up, trying another model")
                    break
                if slept + 1 < tries:
                    wait = 2 * 2 ** slept
                    slept += 1
                    log(f"[ai] {m} busy ({getattr(e, 'code', '') or type(e).__name__}), retrying in {wait}s")
                    time.sleep(wait)
                else:
                    break
            finally:
                pool.release(k)
        log(f"[ai] {m} is overloaded, trying another model")
    raise RuntimeError(f"all models are busy, try again later ({str(last)[:150]})")


def list_models(key):
    """Text models the key can use (names without the 'models/' prefix), best guesses first."""
    out = []
    keys = keypool.parse(key)
    err = None
    for k in keys:  # the first key that can list the models
        client = _client(k)  # keep a reference: a freed client is closed while the pager still needs it
        try:
            names = list(client.models.list())
            break
        except Exception as e:
            err = e
    else:
        raise err or RuntimeError("no API key")
    for m in names:
        acts = getattr(m, "supported_actions", None) or []
        name = (m.name or "").removeprefix("models/")
        if "generateContent" not in acts or not name.startswith("gemini"):
            continue
        if any(x in name for x in ("tts", "image", "embedding", "live", "audio", "robotics", "computer-use",
                                   "banana", "transcribe", "customtools")):
            continue
        out.append(name)
    rank = lambda n: (0 if n.endswith("-latest") else 1, "lite" in n, n)
    return sorted(out, key=rank)


# ------------------------------------------------------------------ subtitle files
_TIME = r"(\d{1,2}:)?\d{1,2}:\d{2}[,.]\d{1,3}"
_CUE_TIME = re.compile(rf"^\s*({_TIME})\s*-->\s*({_TIME})")


def _secs(t):
    t = t.replace(",", ".")
    parts = t.split(":")
    if len(parts) == 2:
        parts = ["0"] + parts
    h, m, s = parts
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_subs(text):
    """SRT or WebVTT -> [(start, end, text)] (tags like <i> removed, multi-line text kept)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    cues, cur = [], None
    for line in text.split("\n"):
        m = _CUE_TIME.match(line)
        if m:
            if cur:
                cues.append(cur)
            cur = [_secs(m.group(1)), _secs(m.group(3)), []]
            continue
        if cur is None:
            continue
        if not line.strip():
            if cur[2]:
                cues.append(cur)
                cur = None
            continue
        cur[2].append(re.sub(r"<[^>]+>|\{\\[^}]*\}", "", line).strip())
    if cur:
        cues.append(cur)
    return [(s, e, "\n".join(x for x in lines if x)) for s, e, lines in cues if any(lines)]


def _instructions(lang, glossary, keep_english, style_text, extra):
    target = LANG_NAMES.get(lang, lang)
    rules = [f"Translate subtitle lines into natural, fluent {target} as a professional subtitle translator would.",
             "Keep each line short and readable; keep the meaning, tone and register of the speaker.",
             "Use the surrounding lines for context, but translate every line on its own: never merge, split, "
             "skip or reorder lines. Return exactly one translation per input id.",
             "Keep line breaks inside a line only where they help; numbers stay as numbers."]
    if keep_english:
        rules.append("Never translate names of apps, products, brands, companies, people, places, features, "
                     "buttons, menus or commands, nor technical or programming terms: keep them exactly in English.")
    if lang == "fa":
        rules.append("Write standard Persian orthography: Persian letters ی and ک (never Arabic ي or ك), the "
                     "zero-width non-joiner where it belongs (می‌روم، کتاب‌ها، خانهٔ من), and Persian punctuation "
                     "(، ؛ ؟ «»). Write ezafe as ـهٔ after a silent heh only where it is standard.")
    keep, pairs, say = pronounce.split_glossary(glossary)
    keep += [t for t, _ in say]  # pronunciation hints only matter for speech: the text keeps the term
    if keep:
        rules.append("Never translate these terms, keep them exactly: " + ", ".join(keep) + ".")
    if pairs:
        rules.append("Always translate these terms this way: " + "; ".join(f'"{t}" -> "{e}"' for t, e in pairs) + ".")
    if style_text:
        rules.append("Tone / style guidance (written in the target language): " + style_text)
    if extra:
        rules.append("Extra instructions from the user: " + extra)
    return "\n".join("- " + r for r in rules)


def translate_srt(path, key, lang="fa", model=DEFAULT_MODEL, glossary=None, keep_english=True, style_text=None,
                  extra=None, out_path=None, progress=None, cancel=None, log=print, batch=120):
    """Translate a subtitle file; writes <name>.<lang>.srt (UTF-8 BOM) and returns its path."""
    from google.genai import types

    with open(path, encoding="utf-8-sig", errors="replace") as f:
        cues = parse_subs(f.read())
    if not cues:
        raise RuntimeError("no subtitles found in the file")
    system = _instructions(lang, glossary, keep_english, style_text, extra)
    schema = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"id": {"type": "INTEGER"},
                                                                          "t": {"type": "STRING"}},
                                         "required": ["id", "t"]}}
    cfg = types.GenerateContentConfig(system_instruction=system,
                                      response_mime_type="application/json", response_schema=schema)
    out = [None] * len(cues)
    for b0 in range(0, len(cues), batch):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled")
        ids = list(range(b0, min(len(cues), b0 + batch)))
        before = [{"id": i, "text": cues[i][2], "translation": out[i]} for i in range(max(0, b0 - 3), b0)]
        for attempt in range(3):  # a second / third pass only for lines the model left out
            todo = [i for i in ids if not out[i]]
            if not todo:
                break
            payload = {"previous_lines_for_context": before,
                       "lines": [{"id": i, "text": cues[i][2]} for i in todo]}
            r = generate(key, model, json.dumps(payload, ensure_ascii=False), cfg, log, cancel)
            try:
                items = json.loads(r.text or "[]")
            except ValueError:
                log("[srt] the model returned invalid JSON, retrying the batch")
                continue
            for it in items if isinstance(items, list) else []:
                i, t = it.get("id"), (it.get("t") or "").strip()
                if isinstance(i, int) and i in todo and t:
                    out[i] = t
        if progress:
            progress(min(len(cues), b0 + batch), len(cues))
    missing = sum(1 for t in out if not t)
    if missing:
        log(f"[srt] {missing} line(s) could not be translated and were kept in the original language")
    base = os.path.splitext(path)[0]
    if base.lower().endswith(".en") or re.search(r"\.[a-z]{2}$", base):
        base = base[:-3]
    out_path = out_path or f"{base}.{lang}.srt"
    if os.path.abspath(out_path) == os.path.abspath(path):  # never overwrite the source file
        out_path = f"{base}.{lang}.translated.srt"
    with open(out_path, "w", encoding="utf-8-sig") as f:
        for n, ((s, e, src), tr) in enumerate(zip(cues, out), 1):
            text = bidi_layout.normalize(pronounce.normalize_fa(tr) if tr and lang == "fa" else (tr or src))
            f.write(srt_cue(n, s, e, text, min_len=0))
    return out_path


# ------------------------------------------------------------------ summaries
SUMMARY_PROMPT = {
    "fa": ("این متن پیاده‌شدهٔ یک ویدیو یا جلسه است (متن اصلی و ترجمهٔ فارسی آن). به فارسی روان بنویس:\n"
           "## خلاصه\nیک پاراگراف کوتاه که موضوع و نتیجهٔ اصلی را بگوید.\n"
           "## نکات کلیدی\nفهرست نکته‌های مهم به ترتیب مطرح‌شدن.\n"
           "## اصطلاحات\nاصطلاح‌ها و نام‌های مهم با توضیح کوتاه (اگر نبود، این بخش را ننویس).\n"
           "## کارها و پرسش‌ها\nکارهایی که باید انجام شود یا پرسش‌های بی‌پاسخ (اگر نبود، این بخش را ننویس).\n"
           "نام‌ها و اصطلاحات فنی را به همان شکل انگلیسی نگه دار. فقط از محتوای متن استفاده کن."),
    "other": ("This is the transcript of a video or meeting (original text and its translation). Write, in {lang}:\n"
              "## Summary\nA short paragraph with the topic and main conclusion.\n"
              "## Key points\nThe important points in the order they came up.\n"
              "## Terms\nImportant terms and names with a short explanation (omit if none).\n"
              "## Action items & open questions\n(omit if none).\nUse only what is in the transcript."),
}


def summarize(text, key, lang="fa", model=DEFAULT_MODEL, max_chars=600_000, log=print, cancel=None):
    """Markdown summary of a transcript."""
    from google.genai import types

    text = text.strip()
    if not text:
        raise RuntimeError("the transcript is empty")
    if len(text) > max_chars:
        text = text[:max_chars // 2] + "\n...\n" + text[-max_chars // 2:]
    prompt = SUMMARY_PROMPT["fa"] if lang == "fa" else SUMMARY_PROMPT["other"].format(lang=LANG_NAMES.get(lang, lang))
    r = generate(key, model, f"{prompt}\n\n---\n{text}",
                 types.GenerateContentConfig(), log, cancel)
    out = (r.text or "").strip()
    if not out:
        raise RuntimeError("the model returned no text")
    return bidi_layout.normalize(out)
