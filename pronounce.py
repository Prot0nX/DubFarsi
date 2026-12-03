"""Pronunciation and spelling rules shared by live dubbing, file dubbing and subtitle translation.

* PRON_RULES: instructions that make the voice say Persian words with standard pronunciation (ezafe,
  homographs, numbers) and English names / terms the way English speakers say them, instead of
  reading them letter by letter or with a Persianized spelling-based reading.
* Glossary entries: an equivalent that starts with "~" is a *pronunciation hint*, not a translation:
  "Nginx" -> "~انجین ایکس" makes the dub say "engine-x" while the subtitles keep "Nginx".
  An empty equivalent still means "never translate", any other equivalent a fixed translation.
* normalize_fa(): Arabic letter forms -> Persian ones (ي ك ى -> ی ک ی), tatweel removed, and the
  zero-width non-joiner put back in the common places (می‌روم، کتاب‌ها) for subtitles and transcripts.
"""
import re

SAY_PREFIX = "~"

PRON_RULES = {
    "fa": (
        "تلفظ: فارسی را با تلفظ معیار، روشن و طبیعی بگو. کسرهٔ اضافه را درست و شنیدنی ادا کن "
        "(مثل «کتابِ من»، «خانهٔ بزرگ») و واژه‌های هم‌نگاشت را از روی معنی جمله درست بخوان "
        "(مثل کُرد و کَرد، مَرد و مُرد، شِکَر و شُکر). واژه‌های عربی‌تبار را با تلفظ فارسی بگو، نه عربی. "
        "نام‌ها و واژه‌های انگلیسی را با تلفظ درست و رایج خود انگلیسی بگو، همان‌طور که یک انگلیسی‌زبان می‌گوید، "
        "نه حرف‌به‌حرف و نه با خواندن فارسی‌شدهٔ املای آن (مثلاً YouTube «یوتیوب»، Python «پایتون»، "
        "Linux «لینوکس»، Microsoft «مایکروسافت»). سرواژه‌هایی که حرف‌به‌حرف گفته می‌شوند (API، CPU، USB، AI، PDF) "
        "را حرف‌به‌حرف با نام انگلیسی حرف‌ها بگو (ای‌پی‌آی، سی‌پی‌یو، یو‌اس‌بی، اِی‌آی، پی‌دی‌اف) و آن‌هایی را که "
        "مثل یک واژه گفته می‌شوند (NASA، JSON) مثل یک واژه. پسوندهای فارسی را بی‌آن‌که تلفظ واژهٔ انگلیسی عوض شود "
        "به آن بچسبان (مثل «فایل‌ها»، «کامیت کردم»). عددها، تاریخ‌ها، ساعت، درصد، واحدها و پول را کامل و طبیعی "
        "به فارسی بگو (۲۰۲۵ «دو هزار و بیست و پنج»، ۳٫۵ «سه و نیم»، ۵۰٪ «پنجاه درصد»، ۲۰ دلار «بیست دلار»، "
        "۵ کیلومتر «پنج کیلومتر») و شمارهٔ نسخه را بخش‌به‌بخش با «نقطه» (Python 3.12 «پایتون سه نقطه دوازده»)."
    ),
    "other": (
        "Pronunciation: speak clearly with the standard pronunciation of the target language. Say names of people "
        "and places from the source language with their original pronunciation (e.g. Persian names such as "
        "Isfahan, Mohammad, Shiraz), not a spelling-based reading. Say English names and terms the way native "
        "speakers do; spell out letter-by-letter acronyms (API, CPU, USB) by letter names and read word-like ones "
        "(NASA, JSON) as words. Read numbers, dates, times, percentages, units and money naturally in full, and "
        "version numbers part by part with 'point' (3.12: 'three point twelve')."
    ),
}


def is_say_hint(eq):
    return bool(eq) and eq.lstrip().startswith(SAY_PREFIX)


def say_text(eq):
    return eq.lstrip()[len(SAY_PREFIX):].strip()


def split_glossary(pairs):
    """[(term, as)] -> (keep, translate, say): terms never translated, fixed translations, and
    pronunciation hints [(term, how to say it)]. A hint with nothing after "~" counts as "keep"."""
    keep, translate, say = [], [], []
    seen = set()
    for term, eq in pairs or []:
        term, eq = (term or "").strip(), (eq or "").strip()
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        if is_say_hint(eq) and say_text(eq):
            say.append((term, say_text(eq)))
        elif not eq or is_say_hint(eq):
            keep.append(term)
        else:
            translate.append((term, eq))
    return keep, translate, say


def say_rule(say, fa=True):
    """Instruction for pronunciation hints (the word itself is not translated)."""
    if not say:
        return ""
    if fa:
        return ("این واژه‌ها را ترجمه نکن و دقیقاً این‌طور تلفظ کن: "
                + "؛ ".join(f"«{t}» را «{s}» بگو" for t, s in say) + ".")
    return "Do not translate these terms; pronounce them exactly like this: " + "; ".join(
        f'"{t}" sounds like "{s}"' for t, s in say) + "."


# ------------------------------------------------------------------ Persian text normalization
_ARABIC_FORMS = str.maketrans({"\u064a": "\u06cc", "\u0643": "\u06a9", "\u0649": "\u06cc", "\u0640": None})
_FA = "\u0600-\u06ff\u200c"
# "می روم" / "نمی دانم" -> "می‌روم" / "نمی‌دانم" (only before a Persian word)
_MI = re.compile(rf"(?<![{_FA}])(ن?می)[ \u00a0]+(?=[\u0600-\u06ff])")
# "کتاب ها" / "کتاب های" -> "کتاب‌ها" / "کتاب‌های" (only after a Persian word, as a whole word)
_HA = re.compile(rf"(?<=[\u0600-\u06ff])[ \u00a0]+(ها(?:ی(?:ی|م|ت|ش|مان|تان|شان)?)?)(?![{_FA}])")


def normalize_fa(text, zwnj=True):
    """Persian letter forms; with zwnj also the zero-width non-joiner in the common places.
    Use zwnj=False on streamed fragments (a word may be split between two of them)."""
    if not text:
        return text
    text = text.translate(_ARABIC_FORMS)
    if zwnj:
        text = _MI.sub("\\1\u200c", text)
        text = _HA.sub("\u200c\\1", text)
    return text
