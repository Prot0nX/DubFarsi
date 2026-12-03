"""Transcript model shared by the log window, the subtitle overlay and the subtitle file writer.

Live transcription arrives in small pieces (original text and its translation). They are grouped
into *blocks*: one utterance with its translation. A block ends after a pause, after the server's
turn_complete (plus a short grace period for late pieces), or after a long finished sentence.
Blocks are closed by `tick()` on a timer as well, so the last cue of a session is not held back.
All text is kept in logical (reading) order.
"""
import os
import time

import bidi_layout

SENTENCE_END = (".", "!", "?", "؟", "…", "»", ":")


class Transcript:
    GAP = 1.8     # seconds of silence that end a block
    GRACE = 0.8   # how long late chunks may still join a block after turn_complete
    LONG = 220    # a finished sentence longer than this starts a new block
    HOLD = 4.0    # an unfinished translation waits this long for its last words

    def __init__(self):
        self.t0 = time.monotonic()
        self.blocks = []
        self.cur = None
        self.on_update = []  # callbacks(block) - block text changed (or a new block started)
        self.on_close = []   # callbacks(block) - block finished, will not change any more

    def reset_clock(self):
        self.t0 = time.monotonic()

    def _new(self, now):
        self.cur = {"src": "", "dst": "", "start": now - self.t0, "end": now - self.t0,
                    "last": now, "closed": None, "done": False}
        self.blocks.append(self.cur)

    def _stale(self, c, now):
        src, dst = c["src"].rstrip(), c["dst"].rstrip()
        if len(src) > self.LONG and src.endswith((".", "?", "!")):
            return True
        if dst and not dst.endswith(SENTENCE_END) and now - c["last"] < self.HOLD:
            return False  # the translation's last words are still on their way
        return (now - c["last"] > self.GAP
                or (c["closed"] and now - c["closed"] > self.GRACE)
                or (len(src) > self.LONG and src.endswith((".", "?", "!"))))

    def finish(self):
        """Close the current block now (pause, stop, status line...)."""
        c, self.cur = self.cur, None
        if c and not c["done"]:
            c["done"] = True
            for cb in self.on_close:
                cb(c)

    def add(self, kind, text):
        now = time.monotonic()
        if self.cur and self._stale(self.cur, now):
            self.finish()
        if not self.cur:
            self._new(now)
        c = self.cur
        c[kind] = bidi_layout.normalize(c[kind] + text)
        c["last"] = now
        c["end"] = now - self.t0
        for cb in self.on_update:
            cb(c)

    def turn(self):
        if self.cur and not self.cur["closed"]:
            self.cur["closed"] = time.monotonic()

    def tick(self):
        if self.cur and self._stale(self.cur, time.monotonic()):
            self.finish()

    def clear(self):
        self.blocks, self.cur = [], None


def _ts(sec, sep=","):
    sec = max(0.0, sec)
    h, rem = divmod(int(sec * 1000), 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def srt_cue(n, start, end, text, min_len=1.0):
    end = max(end, start + min_len)
    return f"{n}\n{_ts(start)} --> {_ts(end)}\n{bidi_layout.normalize(text).strip()}\n\n"


class SubtitleWriter:
    """Appends every finished block to <folder>/<stamp>.srt (translation) and .txt (both texts).
    Files are flushed per cue, so a crash keeps everything written so far. UTF-8 with BOM so that
    players such as MPC-HC show Persian correctly."""

    def __init__(self, folder, srt=True, txt=True, bilingual=False):
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        self.base = os.path.join(folder, stamp)
        self.bilingual = bilingual
        self.n = 0
        self.srt = open(self.base + ".srt", "w", encoding="utf-8-sig") if srt else None
        self.txt = open(self.base + ".txt", "w", encoding="utf-8-sig") if txt else None

    def write(self, block):
        src, dst = block["src"].strip(), block["dst"].strip()
        if not (src or dst):
            return
        if self.srt and dst:
            self.n += 1
            text = f"{dst}\n{src}" if (self.bilingual and src) else dst
            self.srt.write(srt_cue(self.n, block["start"], block["end"], text))
            self.srt.flush()
        if self.txt:
            self.txt.write(f"[{_ts(block['start'], '.')[:8]}]\n")
            if src:
                self.txt.write(src + "\n")
            if dst:
                self.txt.write(dst + "\n")
            self.txt.write("\n")
            self.txt.flush()

    def close(self):
        for f in (self.srt, self.txt):
            if f:
                f.close()
        # drop empty files
        for ext, f in ((".srt", self.srt), (".txt", self.txt)):
            if f:
                try:
                    if os.path.getsize(self.base + ext) <= 3:
                        os.remove(self.base + ext)
                except OSError:
                    pass
