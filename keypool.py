"""Several Gemini API keys used together, so the free-tier limits of each key add up.

The key setting (GEMINI_API_KEY / the key box) may hold more than one key, separated by commas,
semicolons, spaces or new lines. Everything that talks to Gemini asks this module for a key:

  * pick()        the usable key with the fewest running sessions (ties: the least recently used),
                  so parallel file-dubbing sessions and repeated requests spread over all keys;
  * fail()        report an error: a rate limit / quota error puts that key on a cool-down (a few
                  seconds to a minute for a burst, hours for a daily quota), an invalid key is
                  switched off, and the next pick() uses another key;
  * release()     a session using the key ended.

State is kept per process, per set of keys, so a cool-down is remembered between requests.
"""
import re
import threading
import time

BURST_COOLDOWN = 45.0         # 429 for a per-minute limit
DAILY_COOLDOWN = 6 * 3600.0   # 429 for a per-day limit (the free quota resets once a day)
BAD_COOLDOWN = 24 * 3600.0    # key rejected as invalid / without permission


def parse(text):
    """'k1, k2\nk3' -> ['k1', 'k2', 'k3'] (order kept, duplicates removed)."""
    out = []
    for k in re.split(r"[\s,;]+", text or ""):
        if k and k not in out:
            out.append(k)
    return out


def mask(key):
    return "…" + key[-4:] if len(key) > 8 else "…"


def classify(err):
    """What an error says about the key: 'daily', 'burst', 'bad' or None (not a key problem)."""
    msg = str(err)
    low = msg.lower()
    code = getattr(err, "code", None)
    if code == 429 or "RESOURCE_EXHAUSTED" in msg or "429" in msg or "quota" in low:
        if "PerDay" in msg or "per day" in low or "daily" in low:
            return "daily"
        return "burst"
    if ("API key" in msg or "API_KEY" in msg or "PERMISSION_DENIED" in msg or code in (401, 403)
            or "401" in msg or "403" in msg):
        return "bad"
    return None


class KeyPool:
    def __init__(self, keys):
        self.keys = list(keys)
        self._lock = threading.Lock()
        self._until = {k: 0.0 for k in self.keys}   # key -> monotonic time it is usable again
        self._why = {k: "" for k in self.keys}
        self._active = {k: 0 for k in self.keys}    # running sessions per key
        self._last = {k: 0.0 for k in self.keys}    # last time the key was handed out
        self.used = {k: 0 for k in self.keys}       # how often each key was handed out (for the UI / tests)

    def __len__(self):
        return len(self.keys)

    def _usable(self, now):
        return [k for k in self.keys if self._until[k] <= now]

    def pick(self, exclude=()):
        """The best usable key. If every key is cooling down, the one that is ready first (the caller
        may wait wait_time() seconds). `exclude`: keys to avoid when others exist."""
        with self._lock:
            now = time.monotonic()
            cand = [k for k in self._usable(now) if k not in exclude] or self._usable(now)
            if not cand:
                cand = [min(self.keys, key=lambda k: self._until[k])]
            k = min(cand, key=lambda k: (self._active[k], self._last[k]))
            self._active[k] += 1
            self._last[k] = now
            self.used[k] += 1
            return k

    def release(self, key):
        with self._lock:
            if key in self._active and self._active[key] > 0:
                self._active[key] -= 1

    def fail(self, key, err, log=None):
        """Record an error for `key`. Returns the kind from classify() (None = not the key's fault).
        A key that is on cool-down is not picked while other keys are usable."""
        kind = classify(err)
        if kind is None or key not in self._until:
            return kind
        secs = {"burst": BURST_COOLDOWN, "daily": DAILY_COOLDOWN, "bad": BAD_COOLDOWN}[kind]
        with self._lock:
            now = time.monotonic()
            self._until[key] = max(self._until[key], now + secs)
            self._why[key] = kind
            left = len(self._usable(now))
        if log and len(self.keys) > 1:
            what = {"burst": "rate limit", "daily": "daily quota used up", "bad": "invalid key"}[kind]
            log(f"[key] {mask(key)}: {what}, resting it for {int(secs // 60) or 1} min"
                f" - {left} of {len(self.keys)} key(s) ready")
        return kind

    def ok(self, key):
        """A request with this key worked: clear a burst cool-down."""
        with self._lock:
            if self._why.get(key) == "burst":
                self._until[key] = 0.0
                self._why[key] = ""

    def wait_time(self):
        """Seconds until some key is usable again (0 when one is usable now)."""
        with self._lock:
            return max(0.0, min(self._until[k] for k in self.keys) - time.monotonic()) if self.keys else 0.0

    def all_bad(self):
        """True when every key was rejected as invalid (retrying is pointless)."""
        with self._lock:
            now = time.monotonic()
            return bool(self.keys) and all(self._why[k] == "bad" and self._until[k] > now for k in self.keys)


_pools = {}
_pools_lock = threading.Lock()


def get_pool(text):
    """The shared pool for a key setting (same keys -> same pool, so cool-downs persist)."""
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
