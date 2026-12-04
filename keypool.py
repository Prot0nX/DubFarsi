"""Several Gemini API keys used together, so the free-tier limits of each key add up.

The key setting (GEMINI_API_KEY / the key boxes) may hold more than one key, separated by commas,
semicolons, spaces or new lines. Everything that talks to Gemini asks this module for a key:

  * pick()        a new session takes the usable key with the fewest running sessions (ties: the one
                  used least recently), so parallel file-dubbing sessions spread over all keys.
                  pick(prefer=k) keeps a reconnecting session on its own key while that key works:
                  a session-resumption handle only resumes on the key that made it;
  * fail()        report an error: a rate limit puts the key on a short rest, a used-up daily quota
                  rests it until the quota resets (midnight Pacific time, remembered across
                  restarts), a rejected key is switched off for a while; the next pick() uses
                  another key;
  * release()     a session using the key ended;
  * status()      per-key state for the UI.

State is kept per process, per set of keys, so a rest is remembered between requests.
"""
import datetime
import hashlib
import json
import os
import re
import threading
import time

BURST_COOLDOWN = 45.0        # 429 for a per-minute limit...
BURST_MAX = 1800.0           # ...doubled on every 429 in a row (a daily limit whose message does not say so)
BAD_COOLDOWN = 3600.0        # key rejected as invalid / without permission (not remembered on disk)
STATE_FILE = None            # set by the app: where daily-quota rests are remembered between runs


def parse(text):
    """'k1, k2\nk3' -> ['k1', 'k2', 'k3'] (order kept, duplicates removed)."""
    out = []
    for k in re.split(r"[\s,;]+", text or ""):
        if k and k not in out:
            out.append(k)
    return out


def mask(key):
    return "…" + key[-4:] if len(key) > 8 else "…"


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def classify(err):
    """What an error says about the key: 'daily', 'burst', 'bad' or None (not the key's fault)."""
    msg = str(err)
    low = msg.lower()
    code = getattr(err, "code", None)
    if code == 429 or "RESOURCE_EXHAUSTED" in msg or "429" in msg or "quota" in low:
        if "PerDay" in msg or "per day" in low or "daily" in low:
            return "daily"
        return "burst"
    if "location" in low or "region" in low or "country" in low:
        return None  # "user location is not supported": the network (VPN), not the key
    if ("API key" in msg or "API_KEY" in msg or "PERMISSION_DENIED" in msg or code in (401, 403)
            or "401" in msg or "403" in msg):
        return "bad"
    return None


def seconds_to_quota_reset(now=None):
    """Free-tier daily quotas reset at midnight Pacific time."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        pt = now.astimezone(ZoneInfo("America/Los_Angeles"))
    except Exception:  # no time-zone data: assume PST (UTC-8)
        pt = now.astimezone(datetime.timezone(datetime.timedelta(hours=-8)))
    nxt = (pt + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(600.0, (nxt - pt).total_seconds() + 60)


def _load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


class _KeyState:
    __slots__ = ("until", "why", "active", "last", "used", "strikes")

    def __init__(self):
        self.until, self.why, self.active, self.last, self.used = 0.0, "", 0, 0.0, 0
        self.strikes = 0  # rate-limit errors since the key last worked


# Per-key state shared by every pool, so a key keeps its rest when the set of keys is edited.
_keys = {}
_lock = threading.RLock()
_loaded = False


def _state(key):
    """The state of `key` (created on first use; daily-quota rests from earlier runs are restored)."""
    global _loaded
    with _lock:
        if not _loaded and STATE_FILE:
            _loaded = True
            saved, wall, mono = _load_state(), time.time(), time.monotonic()
            _state.saved = {h: (mono + s["until"] - wall) for h, s in saved.items()
                            if isinstance(s, dict) and s.get("until", 0) > wall}
        st = _keys.get(key)
        if st is None:
            st = _keys[key] = _KeyState()
            until = getattr(_state, "saved", {}).get(_hash(key))
            if until:
                st.until, st.why = until, "daily"
        return st


class KeyPool:
    def __init__(self, keys):
        self.keys = list(keys)
        self._lock = _lock
        self._st = {k: _state(k) for k in self.keys}

    def __len__(self):
        return len(self.keys)

    def _usable(self, now):
        return [k for k in self.keys if self._st[k].until <= now]

    def pick(self, prefer=None, exclude=()):
        """The key to use. `prefer`: keep this key if it is usable (a reconnect stays on its key).
        Otherwise the usable key with the fewest running sessions, then the least recently used.
        If every key is resting, the one that is ready first (wait_time() says how long)."""
        with self._lock:
            now = time.monotonic()
            usable = self._usable(now)
            if prefer in usable and prefer not in exclude:
                k = prefer
            else:
                cand = [k for k in usable if k not in exclude] or usable
                if not cand:
                    cand = [min(self.keys, key=lambda k: self._st[k].until)]
                k = min(cand, key=lambda k: (self._st[k].active, self._st[k].last))
            st = self._st[k]
            st.active += 1
            st.last = now
            st.used += 1
            return k

    def release(self, key):
        with self._lock:
            st = self._st.get(key)
            if st and st.active > 0:
                st.active -= 1

    def fail(self, key, err, log=None):
        """Record an error for `key`. Returns the kind from classify() (None = not the key's fault)."""
        kind = classify(err)
        if kind is None or key not in self._st:
            return kind
        with self._lock:
            now = time.monotonic()
            st = self._st[key]
            if kind == "burst":
                st.strikes += 1
            secs = {"burst": min(BURST_MAX, BURST_COOLDOWN * 2 ** (st.strikes - 1)),
                    "daily": seconds_to_quota_reset(), "bad": BAD_COOLDOWN}[kind]
            st.until = max(st.until, now + secs)
            st.why = kind
            left = len(self._usable(now))
        if kind == "daily":
            self._save()
        if log and len(self.keys) > 1:
            what = {"burst": "rate limit", "daily": "daily quota used up", "bad": "key rejected"}[kind]
            until = time.strftime("%H:%M", time.localtime(time.time() + secs))
            log(f"[key] {mask(key)}: {what}, resting it until {until} - {left} of {len(self.keys)} key(s) ready")
        return kind

    def ok(self, key):
        """A request with this key worked: clear its rest (it was a short burst limit or a mistake)."""
        with self._lock:
            st = self._st.get(key)
            if st:
                st.strikes = 0
            if st and st.why:
                was_daily = st.why == "daily"
                st.until, st.why = 0.0, ""
            else:
                return
        if was_daily:
            self._save()

    def _save(self):
        if not STATE_FILE:
            return
        with self._lock:
            mono, wall = time.monotonic(), time.time()
            mine = {_hash(k): {"until": wall + st.until - mono, "why": "daily"}
                    for k, st in _keys.items() if st.why == "daily" and st.until > mono}
            mine_ids = {_hash(k) for k in _keys}
        data = {h: s for h, s in _load_state().items()
                if h not in mine_ids and isinstance(s, dict) and s.get("until", 0) > wall}
        data.update(mine)
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except OSError:
            pass

    def wait_time(self):
        """Seconds until some key is usable again (0 when one is usable now)."""
        with self._lock:
            return max(0.0, min(self._st[k].until for k in self.keys) - time.monotonic()) if self.keys else 0.0

    def all_bad(self):
        """True when every key was rejected (retrying is pointless)."""
        with self._lock:
            now = time.monotonic()
            return bool(self.keys) and all(self._st[k].why == "bad" and self._st[k].until > now for k in self.keys)

    def status(self, key):
        """(state, until) for the UI: state is 'active' (a session uses it), 'ready', 'burst', 'daily' or
        'bad'; until is the wall-clock time a resting key is usable again (else None)."""
        with self._lock:
            st = _keys.get(key)
            if st is None:
                return "ready", None
            left = st.until - time.monotonic()
            if left > 0 and st.why:
                return st.why, time.time() + left
            return ("active" if st.active else "ready"), None


_pools = {}
_pools_lock = threading.Lock()


def get_pool(text):
    """The shared pool for a key setting (same keys -> same pool, so rests persist)."""
    keys = parse(text)
    if not keys:
        raise ValueError("no API key")
    ident = tuple(keys)
    with _pools_lock:
        if ident not in _pools:
            _pools[ident] = KeyPool(keys)
        return _pools[ident]


def first(text):
    ks = parse(text)
    return ks[0] if ks else ""


def status(key):
    """KeyPool.status() for any key, pooled or not."""
    return KeyPool([]).status(key)


def tested(key, err=None):
    """Record the result of a manual test: a working key is cleared of any rest, a failing one rests."""
    p = KeyPool([key])
    return p.fail(key, err) if err is not None else p.ok(key)
