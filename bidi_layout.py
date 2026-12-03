"""Word-level bidirectional text layout for widgets that cannot do paragraph bidi (tkinter Text).

Tk on Windows lays chunks out strictly left-to-right, so a Persian sentence containing English
names, numbers and punctuation comes out with the wrong word order. This module implements the
Unicode bidi algorithm at *token* granularity (words, numbers, spaces, punctuation): it decides
the paragraph direction, breaks lines to a pixel width, and returns every line's tokens in
*visual* left-to-right order, so the widget only has to draw them one after another.
Each word is drawn as its own chunk, so the operating system still shapes Persian letters.
"""
import re

_TOKEN = re.compile(r"(\s+)|([\w\u200c\u200d\u064b-\u065f\u0670]+(?:['.\-+/#_][\w\u200c\u200d\u064b-\u065f\u0670]+)*)|(.)", re.S)  # Arabic combining marks (e.g. the hamza in Persian ezafe) stay in their word
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")
_NUM_OK = set(".,'-/:٫٬")


def _is_rtl_letter(ch):
    o = ord(ch)
    if 0x0660 <= o <= 0x0669 or 0x06F0 <= o <= 0x06F9:  # Arabic-Indic / Persian digits are numbers
        return False
    return (0x0590 <= o <= 0x08FF or 0xFB1D <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF) and ch.isalpha()


def normalize(text):
    """Heh + combining hamza above (the Persian ezafe, e.g. in a word like tose'e) -> the single letter
    U+06C0, which every font draws correctly; the two-character form can show a dotted circle."""
    return text.replace("\u0647\u0654", "\u06c0")


def tokenize(text):
    text = normalize(text)
    return [m.group(0) for m in _TOKEN.finditer(text)]


def classify(tok):
    """'R' strong right-to-left word, 'L' strong left-to-right word, 'N' number, 'W' neutral."""
    for ch in tok:
        if _is_rtl_letter(ch):
            return "R"
        if ch.isalpha():
            return "L"
    if any(ch.isdigit() for ch in tok) and all(ch.isdigit() or ch in _NUM_OK for ch in tok):
        return "N"
    return "W"


def paragraph_is_rtl(text, threshold=0.3):
    """Smart direction: RTL when at least `threshold` of the letters are right-to-left letters.
    (Better than 'first strong character' for lines like 'Antigravity یک محیط توسعه است'.)"""
    rtl = sum(1 for c in text if _is_rtl_letter(c))
    ltr = sum(1 for c in text if c.isalpha() and not _is_rtl_letter(c))
    return rtl > 0 and rtl / (rtl + ltr) >= threshold


def wrap(tokens, measure, max_width):
    """Greedy logical-order line breaking. `measure(str) -> pixels`. Breaks only at whitespace."""
    lines, cur, width = [], [], 0
    for tok in tokens:
        w = measure(tok)
        if tok.isspace():
            if cur:
                cur.append(tok)
                width += w
            continue
        if cur and width + w > max_width:
            while cur and cur[-1].isspace():
                cur.pop()
            lines.append(cur)
            cur, width = [], 0
        cur.append(tok)
        width += w
    while cur and cur[-1].isspace():
        cur.pop()
    if cur:
        lines.append(cur)
    return lines


def _levels(tokens, base_rtl):
    types = [classify(t) for t in tokens]
    base = 1 if base_rtl else 0
    base_dir = "R" if base_rtl else "L"

    last = base_dir  # rule W7: a number that follows an LTR word behaves like LTR text ("Gemini 3.8")
    for i, t in enumerate(types):
        if t in ("R", "L"):
            last = t
        elif t == "N" and last == "L":
            types[i] = "L"

    def strongish(i):  # neutral resolution: numbers act like R
        return {"R": "R", "N": "R", "L": "L"}.get(types[i])

    resolved = list(types)
    i = 0
    while i < len(types):
        if types[i] != "W":
            i += 1
            continue
        j = i
        while j < len(types) and types[j] == "W":
            j += 1
        left = strongish(i - 1) if i > 0 else base_dir
        right = strongish(j) if j < len(types) else base_dir
        d = left if left == right else base_dir
        for k in range(i, j):
            resolved[k] = d
        i = j

    levels, seen_r = [], False
    for t in resolved:
        if t == "R":
            levels.append(1)
            seen_r = True
        elif t == "L":
            levels.append(2 if base else 0)
        else:  # 'N'
            levels.append(2 if (base or seen_r) else 0)
    return types, levels


def visual_line(tokens, base_rtl):
    """Return [(text_to_draw, level)] in left-to-right visual order for one line of tokens."""
    if not tokens:
        return []
    types, levels = _levels(tokens, base_rtl)
    order = list(range(len(tokens)))
    for lvl in range(max(levels), 0, -1):  # rule L2: reverse runs, highest level first
        i = 0
        while i < len(order):
            if levels[order[i]] >= lvl:
                j = i
                while j < len(order) and levels[order[j]] >= lvl:
                    j += 1
                order[i:j] = order[i:j][::-1]
                i = j
            else:
                i += 1
    out = []
    for k in order:
        t = tokens[k]
        if types[k] == "W" and levels[k] % 2 == 1:  # mirrored glyphs for brackets in RTL runs
            t = t.translate(_MIRROR)
        out.append((t, levels[k]))
    return out


def layout(text, measure, max_width, force_rtl=None):
    """Full pipeline. Returns (is_rtl, [[(text, level), ...] per visual line])."""
    rtl = paragraph_is_rtl(text) if force_rtl is None else force_rtl
    lines = wrap(tokenize(text), measure, max_width)
    return rtl, [visual_line(line, rtl) for line in lines]


def to_visual_string(visual):
    """Visual-order string in the same convention as python-bidi's get_display (for testing)."""
    return "".join(t[::-1] if (lvl % 2 == 1 and classify(t) == "R") else t for t, lvl in visual)
