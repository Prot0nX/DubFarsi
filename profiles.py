"""settings.json: named profiles of dubbing settings plus app-wide preferences; glossary.json.

Old flat settings files (one set of options, no "profiles" key) are migrated into a profile
called "Default" and their "keep" list moves into the glossary, so nothing is lost.

glossary.json holds a global word list (used by every profile) and one list per profile:
    {"global": [{"term": ..., "as": ...}], "profiles": {"Film": [...]}}
The old format (a plain list) is read as the global list.
"""
import csv
import datetime
import io
import json
import os

DEFAULT_PROFILE = {
    "app": "(Whole system)", "out": "(Default output)", "lang": "Persian (fa)", "voice": "",
    "duck": 20, "skip_silence": True, "style": "Natural & conversational", "custom": "",
    "keep_en": True, "catchup": True, "subs_only": False, "volume": 100,
    "vad": True,        # Silero speech detection (skips music / noise); off = level gate only
    "triggers": "",     # comma-separated app names that switch to this profile automatically
}

DEFAULT_PREFS = {
    "ui_lang": "fa", "theme": "light", "font_size": 14,
    "overlay": {"enabled": False, "size": 26, "color": "#ffffff", "box": True, "show_src": False,
                "locked": False, "hide_after": 6, "x": None, "y": None, "w": None},
    "save_subs": False, "subs_dir": "", "subs_bilingual": False,
    "tray": True, "close_to_tray": False,
    "hotkeys": {"toggle": "ctrl+alt+d", "mute": "ctrl+alt+m", "overlay": "ctrl+alt+s",
                "replay": "ctrl+alt+r", "mini": "", "mic": ""},
    "auto": False, "auto_stop_min": 2,
    "auto_profile": False,
    "rate_in": 0.0, "rate_out": 0.0, "usage_total_in": 0.0, "usage_total_out": 0.0,
    "glossary_on": True,
    # cost limits: unit "min" (minutes of audio sent) or "usd" (needs the prices); 0 = no limit
    "cap_unit": "min", "cap_daily": 0.0, "cap_session": 0.0,
    "usage_daily": {},  # "YYYY-MM-DD": [minutes sent, minutes received]
    # microphone translation (two-way calls)
    "mic": {"device": "", "out": "", "lang": "English (en)", "voice": "", "with_main": False, "vad": True},
    # file dubbing
    "file": {"parallel": 3, "format": "mkv", "hardsub": False, "sync": True, "speed": "1x", "orig": 25,
             "out_dir": "", "cookies_browser": "", "cookies_file": ""},
    # text AI (subtitle translation, summaries)
    "text_model": "gemini-3.8-flash",
    # history of live sessions
    "history_on": True, "history_dir": "",
    # startup
    "start_minimized": True,
    "mini": {"x": None, "y": None},
}


def _merge(defaults, data):
    out = dict(defaults)
    for k, v in (data or {}).items():
        if isinstance(v, dict) and isinstance(defaults.get(k), dict):
            out[k] = _merge(defaults[k], v)
        else:
            out[k] = v
    return out


class Store:
    def __init__(self, folder):
        self.path = os.path.join(folder, "settings.json")
        self.gpath = os.path.join(folder, "glossary.json")
        data = self._read(self.path, {})
        glossary = self._read(self.gpath, None)
        if "profiles" not in data:  # migrate the old flat format
            old = {k: v for k, v in data.items() if k in DEFAULT_PROFILE or k == "keep"}
            keep = old.pop("keep", "") or ""
            data = {"active": "Default", "profiles": {"Default": old}, "prefs": {}}
            if glossary is None:
                glossary = [{"term": w.strip(), "as": ""} for w in keep.replace("،", ",").split(",") if w.strip()]
        self.active = data.get("active") or "Default"
        self.profiles = {n: _merge(DEFAULT_PROFILE, p) for n, p in (data.get("profiles") or {}).items()}
        if not self.profiles:
            self.profiles = {"Default": dict(DEFAULT_PROFILE)}
        if self.active not in self.profiles:
            self.active = next(iter(self.profiles))
        self.prefs = _merge(DEFAULT_PREFS, data.get("prefs"))
        if isinstance(glossary, dict):
            self.glossary = list(glossary.get("global") or [])
            self.pglossary = {k: list(v or []) for k, v in (glossary.get("profiles") or {}).items()}
        else:
            self.glossary = list(glossary or [])
            self.pglossary = {}
        self.save()

    @staticmethod
    def _read(path, default):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def profile(self):
        return self.profiles[self.active]

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"active": self.active, "profiles": self.profiles, "prefs": self.prefs},
                          f, indent=2, ensure_ascii=False)
            pg = {k: v for k, v in self.pglossary.items() if v and k in self.profiles}
            with open(self.gpath, "w", encoding="utf-8") as f:
                json.dump({"global": self.glossary, "profiles": pg}, f, indent=2, ensure_ascii=False)
        except OSError:
            pass

    # ------------------------------------------------------------ glossary
    def glossary_list(self, scope):
        """scope None = the global list, else a profile name (its list is created on demand)."""
        if scope is None:
            return self.glossary
        return self.pglossary.setdefault(scope, [])

    def glossary_pairs(self, profile=None):
        """Global terms plus the profile's own; a profile entry overrides a global one."""
        merged = {}
        for g in self.glossary + (self.pglossary.get(profile, []) if profile else []):
            term = g.get("term", "").strip()
            if term:
                merged[term.lower()] = (term, g.get("as", ""))
        return list(merged.values())

    def rename_profile_glossary(self, old, new, copy=False):
        if old in self.pglossary:
            items = [dict(e) for e in self.pglossary[old]]
            self.pglossary[new] = items
            if not copy:
                del self.pglossary[old]

    # ------------------------------------------------------------ daily usage (cost limits)
    @staticmethod
    def today():
        return datetime.date.today().isoformat()

    def add_daily(self, sent_min, recv_min):
        d = self.prefs.setdefault("usage_daily", {})
        cur = d.get(self.today(), [0.0, 0.0])
        d[self.today()] = [cur[0] + sent_min, cur[1] + recv_min]
        for k in sorted(d)[:-60]:  # keep two months
            del d[k]

    def daily(self):
        return tuple(self.prefs.get("usage_daily", {}).get(self.today(), [0.0, 0.0]))


def glossary_to_csv(items):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["term", "as"])
    for e in items:
        w.writerow([e.get("term", ""), e.get("as", "")])
    return buf.getvalue()


def glossary_from_csv(text):
    """Rows of term,equivalent (a header row 'term,as' is skipped; ; or tab separators work too)."""
    try:
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    out = []
    for row in csv.reader(io.StringIO(text), dialect):
        if not row or not row[0].strip():
            continue
        term = row[0].strip().lstrip("﻿")
        eq = row[1].strip() if len(row) > 1 else ""
        if term.lower() in ("term", "word", "واژه") and not out:
            continue
        out.append({"term": term, "as": eq})
    return out
