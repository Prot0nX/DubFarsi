"""History of live sessions: every session's transcript is appended, block by block, to
history/<YYYY-MM-DD_HH-MM-SS>.jsonl (so nothing is lost on a crash):

    {"type": "meta", "started": "...", "profile": "...", "app": "...", "lang": "fa"}
    {"s": 12.3, "e": 15.0, "src": "original", "dst": "translation"}
    ...
    {"type": "end", "duration": 812.4, "sent": 10.2, "recv": 9.8}

Listing, full-text search and exports (SRT / TXT / Markdown) read those files.
"""
import datetime
import json
import os
import time

from transcript import _ts, srt_cue


class HistoryWriter:
    def __init__(self, folder, **meta):
        os.makedirs(folder, exist_ok=True)
        self.t0 = time.monotonic()
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        self.path = os.path.join(folder, stamp + ".jsonl")
        self.n = 0
        self.f = open(self.path, "w", encoding="utf-8")
        self._put({"type": "meta", "started": datetime.datetime.now().isoformat(timespec="seconds"), **meta})

    def _put(self, obj):
        self.f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.f.flush()

    def write(self, block):
        src, dst = block["src"].strip(), block["dst"].strip()
        if src or dst:
            self.n += 1
            self._put({"s": round(block["start"], 2), "e": round(block["end"], 2), "src": src, "dst": dst})

    def close(self, **end):
        try:
            self._put({"type": "end", "duration": round(time.monotonic() - self.t0, 1), **end})
            self.f.close()
        except (OSError, ValueError):
            pass
        if self.n == 0:  # nothing was said: don't keep an empty session
            try:
                os.remove(self.path)
            except OSError:
                pass


def load(path):
    """(meta dict, [block dicts], end dict)"""
    meta, blocks, end = {}, [], {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get("type") == "meta":
                    meta = o
                elif o.get("type") == "end":
                    end = o
                else:
                    blocks.append(o)
    except OSError:
        pass
    return meta, blocks, end


def sessions(folder):
    """Newest first: [{"path", "started", "title", "count", "duration", "profile", "app", "lang"}]"""
    out = []
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".jsonl")]
    except OSError:
        return out
    for n in sorted(names, reverse=True):
        p = os.path.join(folder, n)
        meta, blocks, end = load(p)
        first = next((b.get("dst") or b.get("src") for b in blocks if (b.get("dst") or b.get("src"))), "")
        dur = end.get("duration") or (blocks[-1].get("e", 0) if blocks else 0)
        out.append({"path": p, "started": meta.get("started", n[:19]).replace("T", " "), "title": first[:80],
                    "count": len(blocks), "duration": dur, "profile": meta.get("profile", ""),
                    "app": meta.get("app", ""), "lang": meta.get("lang", ""), "summary": _summary_path(p)})
    return out


def _summary_path(path):
    p = os.path.splitext(path)[0] + ".summary.md"
    return p if os.path.isfile(p) else None


def summary_path(path):
    return os.path.splitext(path)[0] + ".summary.md"


def search(folder, query, limit=300):
    """Case-insensitive search in every session: [(session path, block index, block)]."""
    q = query.strip().lower()
    hits = []
    if not q:
        return hits
    for s in sessions(folder):
        _, blocks, _ = load(s["path"])
        for i, b in enumerate(blocks):
            if q in b.get("src", "").lower() or q in b.get("dst", "").lower():
                hits.append((s["path"], i, b))
                if len(hits) >= limit:
                    return hits
    return hits


def as_text(blocks, with_src=True):
    lines = []
    for b in blocks:
        lines.append(f"[{_ts(b.get('s', 0), '.')[:8]}]")
        if with_src and b.get("src"):
            lines.append(b["src"])
        if b.get("dst"):
            lines.append(b["dst"])
        lines.append("")
    return "\n".join(lines)


def export(path, fmt, dest):
    """Write the session as 'srt', 'txt' or 'md' to dest."""
    meta, blocks, end = load(path)
    with open(dest, "w", encoding="utf-8-sig") as f:
        if fmt == "srt":
            n = 0
            for b in blocks:
                if b.get("dst"):
                    n += 1
                    f.write(srt_cue(n, b.get("s", 0), b.get("e", 0), b["dst"]))
        elif fmt == "md":
            f.write(f"# {meta.get('started', '').replace('T', ' ')}\n\n")
            if meta.get("app"):
                f.write(f"- source: {meta.get('app')}\n")
            if end.get("duration"):
                f.write(f"- duration: {end['duration'] / 60:.1f} min\n")
            f.write("\n")
            for b in blocks:
                f.write(f"**{_ts(b.get('s', 0), '.')[:8]}**  \n")
                if b.get("src"):
                    f.write(f"> {b['src']}\n\n")
                if b.get("dst"):
                    f.write(f"{b['dst']}\n\n")
        else:
            f.write(as_text(blocks))
    return dest


def delete(path):
    for p in (path, summary_path(path)):
        try:
            os.remove(p)
        except OSError:
            pass
