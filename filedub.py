"""Dub a local video / audio file: decode its audio with ffmpeg, stream it through the Live
Translate model at (about) real-time pace, and lay every dubbed sentence on a timeline at the
moment its speech started. Produces:

    <name>.<lang>.wav           the dub track alone (24 kHz mono)
    <name>.<lang>.srt           translation subtitles
    <name>.dubbed.mkv / .mp4    the original + a mixed track (original lowered under the dub) +
                                subtitles (optionally burned into the picture)

Faster than real time: the audio is cut at quiet moments into `parallel` pieces that are dubbed
by that many Live sessions at once (each keeps its context across reconnects with session
resumption). Sync: each sentence is placed at its speech onset; when it would run into the next
sentence it is sped up (ffmpeg atempo, pitch kept) by up to MAX_STRETCH instead of being pushed
later, so the dub does not drift behind the picture.
"""
import argparse
import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

import numpy as np

import dubber
import keypool
import pronounce
from transcript import srt_cue

IN_RATE, OUT_RATE = dubber.IN_RATE, dubber.OUT_RATE
CHUNK = int(IN_RATE * 0.1)  # 100 ms
SILENT_RMS = 60      # dub audio quieter than this is silence
SENTENCE_GAP = 0.6   # seconds of silence that end a dubbed sentence
TAIL_SILENCE = 4.0   # seconds of silence sent after the file ends, so the last words are translated
MAX_STRETCH = 1.35   # at most this much faster than the model spoke, to fit a sentence in its slot
MIN_PIECE = 60.0     # parallel pieces are at least this long (seconds)
NOWIN = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW


def ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def fonts_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (getattr(sys, "_MEIPASS", None), dubber.BASE_DIR, here):
        if base and os.path.isdir(os.path.join(base, "fonts")):
            return os.path.join(base, "fonts")
    return None


def probe(ffmpeg, path):
    """(duration seconds or None, has_video)"""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=NOWIN)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
    has_video = bool(re.search(r"Stream #\S+.*Video:", r.stderr)) and "attached pic" not in r.stderr
    return dur, has_video


def decode(ffmpeg, path):
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path, "-vn", "-ac", "1",
                        "-ar", str(IN_RATE), "-f", "s16le", "-"], capture_output=True, creationflags=NOWIN)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("ffmpeg could not read the audio: " + r.stderr.decode("utf-8", "replace")[-300:])
    return r.stdout


SENTENCE_END = (".", "!", "?", "؟", "…", "!", "»")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟…])\s+")


def subtitle_cues(raw, join_gap=1.5, max_chars=90):
    """Turn per-utterance cues into readable subtitles: a pause in the dub can cut a sentence in
    two, so pieces that don't end a sentence are joined with the next one; then long cues are split
    at sentence ends, sharing their time by text length."""
    merged = []
    for s, e, text in sorted(raw):
        text = text.strip()
        if not text:
            continue
        if merged:
            ps, pe, pt = merged[-1]
            if not pt.endswith(SENTENCE_END) and s - pe < join_gap:
                merged[-1] = (ps, max(pe, e), pt + " " + text)
                continue
        merged.append((s, e, text))
    out = []
    for s, e, text in merged:
        parts = [p for p in _SENTENCE_SPLIT.split(text) if p.strip()]
        if len(text) <= max_chars or len(parts) < 2:
            out.append((s, e, text))
            continue
        groups, cur = [], ""  # pack sentences into groups of up to max_chars
        for p in parts:
            if cur and len(cur) + 1 + len(p) > max_chars:
                groups.append(cur)
                cur = p
            else:
                cur = f"{cur} {p}".strip()
        groups.append(cur)
        total = sum(len(g) for g in groups)
        t = s
        for g in groups:
            dt = (e - s) * len(g) / total
            out.append((t, t + dt, g))
            t += dt
    return out


# ------------------------------------------------------------------ splitting / assembling
def split_points(pcm, parts, min_piece=MIN_PIECE, search=20.0):
    """Cut 16 kHz PCM into up to `parts` pieces [(start_sample, end_sample)], each cut placed at the
    quietest 0.6 s within `search` seconds of an even split, so no word is cut in half."""
    n = len(pcm) // 2
    dur = n / IN_RATE
    parts = max(1, min(int(parts), int(dur // min_piece) or 1))
    if parts == 1:
        return [(0, n)]
    hop = IN_RATE // 10
    a = np.frombuffer(pcm, np.int16)[: n // hop * hop].astype(np.float32).reshape(-1, hop)
    rms = np.sqrt((a * a).mean(axis=1))
    smooth = np.convolve(rms, np.ones(6) / 6, mode="same")
    cuts = [0]
    for k in range(1, parts):
        target = int(k * len(rms) / parts)
        lo = max(cuts[-1] + 100, target - int(search * 10))
        hi = min(len(rms) - 100, target + int(search * 10))
        cuts.append(lo + int(np.argmin(smooth[lo:hi])) if hi > lo else target)
    bounds = [c * hop for c in cuts] + [n]
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]


def _trim(a, level=300, pad=0.05):
    loud = np.flatnonzero(np.abs(a) > level)
    if not loud.size:
        return a[:0]
    p = int(OUT_RATE * pad)
    return a[max(0, loud[0] - p): loud[-1] + p]


def atempo(ffmpeg, a, rate):
    """Speed 24 kHz int16 speech up by `rate` keeping its pitch. None if ffmpeg failed."""
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(OUT_RATE),
                            "-ac", "1", "-i", "-", "-filter:a", f"atempo={rate:.4f}", "-f", "s16le", "-"],
                           input=a.tobytes(), capture_output=True, creationflags=NOWIN, timeout=60)
        if r.returncode == 0 and r.stdout:
            return np.frombuffer(r.stdout, np.int16)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def assemble(sentences, length, ffmpeg=None, max_rate=MAX_STRETCH):
    """Place dubbed sentences [{"anchor": sec, "audio": bytes, "text": str}] on one timeline.
    A sentence starts at its anchor (speech onset in the source) or right after the previous one;
    with ffmpeg given, one that would overrun the next anchor is sped up to fit (up to max_rate).
    Returns (int16 track, [(start, end, text)], number of sentences sped up)."""
    sents = sorted((s for s in sentences if s.get("audio")), key=lambda s: s["anchor"])
    placed, t, stretched = [], 0.0, 0
    for i, s in enumerate(sents):
        a = _trim(np.frombuffer(bytes(s["audio"]), np.int16))
        if a.size == 0:
            if s.get("text", "").strip() and placed:  # text without audio: belongs to the previous sentence
                st, pa, pt = placed[-1]
                placed[-1] = (st, pa, (pt + " " + s["text"]).strip())
            continue
        start = max(s["anchor"], t)
        dur = a.size / OUT_RATE
        if ffmpeg and i + 1 < len(sents):
            avail = sents[i + 1]["anchor"] - start - 0.1
            if avail > 0.4 and dur > avail * 1.03:
                b = atempo(ffmpeg, a, min(max_rate, dur / avail))
                if b is not None and b.size:
                    a, dur = b, b.size / OUT_RATE
                    stretched += 1
        placed.append((start, a, s.get("text", "")))
        t = start + dur + 0.08
    length = max(length, t) + 1.0
    track = np.zeros(int(length * OUT_RATE), np.int16)
    cues = []
    for start, a, text in placed:
        i = int(start * OUT_RATE)
        n = min(a.size, track.size - i)
        if n > 0:
            track[i:i + n] = a[:n]
        cues.append((start, start + a.size / OUT_RATE, text))
    return track, cues, stretched


# ------------------------------------------------------------------ one live piece
class ChunkDubber:
    """Dubs one piece of the file (pcm, starting at `offset` seconds) through its own Live session."""

    def __init__(self, pcm, offset, args, speed, log, cancel, tag=""):
        self.pcm, self.offset, self.args = pcm, offset, args
        self.speed, self.log, self.cancel, self.tag = speed, log, cancel, tag
        self.total = len(pcm) / 2 / IN_RATE
        self.pos = 0.0       # seconds of this piece fed so far
        self.cursor = 0.0    # where this piece's dub has got to (piece time)
        self.onsets = []     # piece times where speech started
        self.sentences = []  # {"anchor": file seconds, "audio": bytearray, "text": str}
        self.cur = None
        self.silent_run = 0.0
        self.pending_text = ""
        self.last_cue_wall = 0.0
        self.sent = self.recv = 0.0
        self.last_audio = time.monotonic()
        self.resume_handle = None
        self.resume_ok = getattr(args, "resume", True)
        self.fed_all = False
        self.on_progress = lambda: None

    def _say(self, msg):
        self.log(f"[file{self.tag}] {msg}")

    async def _feeder(self, q):
        pcm = self.pcm
        total = len(pcm) // 2
        t0 = time.monotonic()
        for i in range(0, total, CHUNK):
            if self.cancel and self.cancel.is_set():
                break
            await q.put(pcm[i * 2:(i + CHUNK) * 2])
            self.pos = min(total, i + CHUNK) / IN_RATE
            self.on_progress()
            ahead = t0 + self.pos / self.speed - time.monotonic()
            if ahead > 0:
                await asyncio.sleep(ahead)
        await q.put(None)

    async def _sender(self, session, q):
        import vad

        gate = self.args.gate
        sg = vad.SpeechGate(use_vad=getattr(self.args, "vad", True), gate=gate or 100.0) if gate > 0 else None
        hang = 2.5  # keep sending a little silence so each sentence is finished
        last_voice, ended = -1e9, True
        pre = []
        while True:
            pcm = await q.get()
            if pcm is None:
                # The model holds back the last words of a sentence until more audio arrives, and
                # audio_stream_end alone does not flush them. Feed real silence (paced) so it finishes.
                silence = bytes(CHUNK * 2)
                for _ in range(int(TAIL_SILENCE / 0.1)):
                    await self._send(session, silence)
                    await asyncio.sleep(0.1 / self.speed)
                await session.send_realtime_input(audio_stream_end=True)
                self.fed_all = True
                return
            now = self.pos
            if sg is None or sg.is_speech(pcm):
                last_voice = now
            if sg is not None and now - last_voice > hang:
                pre = (pre + [pcm])[-3:]
                if not ended:
                    await session.send_realtime_input(audio_stream_end=True)
                    ended = True
                continue
            if ended:
                self.onsets.append(max(0.0, now - 0.1 * (len(pre) + 1)))
                for p in pre:
                    await self._send(session, p)
                pre = []
            ended = False
            await self._send(session, pcm)

    async def _send(self, session, pcm):
        from google.genai import types

        await session.send_realtime_input(audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={IN_RATE}"))
        self.sent += len(pcm) / 2 / IN_RATE

    def _end_sentence(self):
        c, self.cur = self.cur, None
        self.silent_run = 0.0
        if c is not None and c["audio"]:
            self.sentences.append(c)
            self.last_cue_wall = time.monotonic()

    async def _receiver(self, session):
        while True:
            async for msg in session.receive():
                upd = getattr(msg, "session_resumption_update", None)
                if upd and upd.resumable and upd.new_handle:
                    self.resume_handle = upd.new_handle
                if getattr(msg, "go_away", None):
                    raise dubber.Reconnect("server GoAway")
                sc = msg.server_content
                if not sc:
                    continue
                if sc.model_turn:
                    for part in sc.model_turn.parts or []:
                        if part.inline_data and part.inline_data.data:
                            self._audio(part.inline_data.data)
                if sc.output_transcription and sc.output_transcription.text:
                    text = sc.output_transcription.text
                    if self.cur is not None:
                        self.cur["text"] += text
                    elif self.sentences and time.monotonic() - self.last_cue_wall < 2.5:
                        self.sentences[-1]["text"] += text  # late words of the sentence that just ended
                    else:  # text before its audio: keep it for the next sentence
                        self.pending_text += text
                if getattr(sc, "turn_complete", False) or sc.interrupted:
                    self._end_sentence()

    def _audio(self, data):
        """The model streams audio continuously in real time, including silence between (and
        after) sentences. Silent chunks are dropped; a run of silence ends the current sentence."""
        secs = len(data) / 2 / OUT_RATE
        self.recv += secs
        a = np.frombuffer(data, np.int16).astype(np.float32)
        if a.size == 0 or float(np.sqrt(np.mean(a * a))) < SILENT_RMS:
            if self.cur is not None:
                self.silent_run += secs
                if self.silent_run >= SENTENCE_GAP:
                    self._end_sentence()
                else:  # short pause inside a sentence: keep it so the speech sounds natural
                    self.cur["audio"].extend(data)
                    self.cursor += secs
            return
        self.silent_run = 0.0
        self.last_audio = time.monotonic()
        if self.cur is None:  # a new sentence: anchor it to its speech onset
            self.onsets = [o for o in self.onsets if o >= self.cursor - 0.5]
            anchor = self.onsets.pop(0) if self.onsets and self.onsets[0] <= self.pos else self.cursor
            self.cursor = max(self.cursor, anchor)
            # the raw onset: assemble() fits the sentence between it and the next one
            self.cur = {"anchor": self.offset + anchor, "audio": bytearray(), "text": self.pending_text}
            self.pending_text = ""
        self.cur["audio"].extend(data)
        self.cursor += secs

    async def _session(self, client, q, connected):
        handle = self.resume_handle if self.resume_ok else None
        config = dubber.build_config(self.args, resume=self.resume_ok, handle=handle)
        async with client.aio.live.connect(model=self.args.model, config=config) as session:
            connected[0] = True
            self._say(f"connected ({(self.offset + self.pos) / 60:.1f} min){' - resumed' if handle else ''}")
            send = asyncio.create_task(self._sender(session, q))
            recv = asyncio.create_task(self._receiver(session))
            try:
                while True:
                    for t in (send, recv):
                        if t.done():
                            t.result()  # raise errors
                    if send.done():  # all audio sent: wait until the dub falls silent
                        if time.monotonic() - self.last_audio > 5:
                            return True
                    if self.cancel and self.cancel.is_set():
                        return True
                    await asyncio.sleep(0.2)
            finally:
                for t in (send, recv):
                    t.cancel()
                await asyncio.gather(send, recv, return_exceptions=True)
                self._end_sentence()

    async def run(self, pool):
        """pool: a keypool.KeyPool. Each (re)connect takes the least busy key, so parallel pieces
        spread over all keys, and a key at its limit is rested while the others carry on."""
        q = asyncio.Queue(maxsize=20)
        feeder = asyncio.create_task(self._feeder(q))
        backoff = 1.0
        cur = None  # this piece's key: reconnects stay on it (its resumption handle only works there)
        try:
            while True:
                if len(pool) > 1 and pool.wait_time() > 0:  # every key is resting
                    await asyncio.sleep(min(pool.wait_time(), 15))
                key = pool.pick(prefer=cur)
                if cur is not None and key != cur:
                    self.resume_handle = None
                    self._say(f"switched to key {keypool.mask(key)}")
                cur = key
                connected = [False]
                try:
                    if await self._session(dubber.client_for(key), q, connected):
                        return
                except dubber.Reconnect as e:
                    self._say(f"reconnect: {e}")
                    backoff = 1.0
                except Exception as e:
                    msg = str(e)
                    kind = pool.fail(key, e, self.log)
                    if kind == "bad":
                        if pool.all_bad():
                            raise
                        continue  # another key is still valid
                    if not connected[0] and self.resume_handle:
                        self.resume_handle = None  # could not resume: start a fresh session
                    elif dubber.is_config_error(msg):
                        if not connected[0] and self.resume_ok:
                            self.resume_ok = False
                            self._say("retrying without session resumption")
                            continue
                        raise
                    busy = kind in ("burst", "daily")
                    if busy and len(pool) > 1:
                        backoff = 1.0  # the next try uses another key
                    self._say(("waiting for a free session (API limit)" if busy else "session ended: ")
                              + ("" if busy else f"{type(e).__name__}: {msg[:150]}"))
                    await asyncio.sleep(backoff * (4 if busy and len(pool) == 1 else 1))
                    backoff = min(backoff * 2, 15)
                finally:
                    pool.release(key)
                if self.fed_all or (self.cancel and self.cancel.is_set()):
                    return
        finally:
            feeder.cancel()
            await asyncio.gather(feeder, return_exceptions=True)


# ------------------------------------------------------------------ the whole file
class FileDubber:
    def __init__(self, path, args, key, outdir=None, speed=1.0, orig_volume=0.25,
                 log=print, progress=None, cancel=None, parallel=1, fmt="mkv", hardsub=False, sync=True):
        self.path, self.args, self.key = path, args, key
        self.outdir = outdir or os.path.dirname(os.path.abspath(path))
        self.speed = max(0.5, min(2.0, speed))
        self.orig_volume = orig_volume
        self.log, self.progress = log, progress or (lambda pos, dur: None)
        self.cancel = cancel  # threading.Event
        self.parallel = max(1, min(8, int(parallel)))
        self.fmt = fmt if fmt in ("mkv", "mp4") else "mkv"
        self.hardsub, self.sync = hardsub, sync
        self.workers = []
        self.dur = 0.0

    @property
    def sent(self):
        return sum(w.sent for w in self.workers)

    @property
    def recv(self):
        return sum(w.recv for w in self.workers)

    def _progress(self):
        self.progress(sum(w.pos for w in self.workers), self.dur)

    async def _run_all(self):
        pool = keypool.get_pool(self.key)
        if len(pool) > 1:
            self.log(f"[file] using {len(pool)} API keys for {len(self.workers)} session(s)")

        async def start(i, w):
            await asyncio.sleep(i * 1.5)  # don't open every session in the same second
            await w.run(pool)

        tasks = [asyncio.create_task(start(i, w)) for i, w in enumerate(self.workers)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for t in done:
                t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def run(self):
        """Blocking. Returns the list of written files."""
        ffmpeg = ffmpeg_exe()
        if not ffmpeg:
            raise RuntimeError("ffmpeg not found (install imageio-ffmpeg or put ffmpeg on PATH)")
        dur, has_video = probe(ffmpeg, self.path)
        self.log(f"[file] reading audio of {os.path.basename(self.path)} ({(dur or 0) / 60:.1f} min)...")
        pcm = decode(ffmpeg, self.path)
        self.dur = dur = dur or len(pcm) / 2 / IN_RATE
        pieces = split_points(pcm, self.parallel)
        multi = len(pieces) > 1
        self.workers = [ChunkDubber(pcm[a * 2:b * 2], a / IN_RATE, self.args, self.speed, self.log, self.cancel,
                                    tag=f" {i + 1}/{len(pieces)}" if multi else "")
                        for i, (a, b) in enumerate(pieces)]
        for w in self.workers:
            w.on_progress = self._progress
        self.log(f"[file] dubbing at {self.speed:g}x with {len(pieces)} parallel session(s) - "
                 f"about {dur / self.speed / len(pieces) / 60:.0f} min")
        asyncio.run(self._run_all())
        if self.cancel and self.cancel.is_set():
            raise RuntimeError("cancelled")
        sentences = [s for w in self.workers for s in w.sentences]
        if not sentences:
            raise RuntimeError("no dub audio was received")
        self.log("[file] placing sentences on the timeline...")
        track, cues, stretched = assemble(sentences, dur, ffmpeg if self.sync else None)
        if stretched:
            self.log(f"[file] {stretched} sentence(s) sped up slightly to stay in sync")
        self.log("[file] writing output files...")
        return self._write_outputs(ffmpeg, dur, has_video, track, cues)

    # ------------------------------------------------------------ outputs
    def _write_outputs(self, ffmpeg, dur, has_video, track, raw_cues):
        lang = self.args.lang
        base = os.path.join(self.outdir, os.path.splitext(os.path.basename(self.path))[0])
        os.makedirs(self.outdir, exist_ok=True)
        wav = f"{base}.{lang}.wav"
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(OUT_RATE)
            w.writeframes(track.tobytes())
        srt = f"{base}.{lang}.srt"
        with open(srt, "w", encoding="utf-8-sig") as f:
            cues = subtitle_cues(raw_cues)
            for n, (s, e, text) in enumerate(cues, 1):
                e = max(e, s + 1.2)  # readable minimum...
                if n < len(cues):    # ...but never overlapping the next subtitle
                    e = min(e, max(s + 0.3, cues[n][0] - 0.05))
                if lang == "fa":
                    text = pronounce.normalize_fa(text)
                f.write(srt_cue(n, s, e, text, min_len=0))
        out = [wav, srt]
        mux = self._mux(ffmpeg, wav, srt, has_video, base)
        if mux:
            out.append(mux)
        return out

    def _mux(self, ffmpeg, wav, srt, has_video, base):
        lang = self.args.lang
        tag = "per" if lang == "fa" else lang
        v = self.orig_volume
        mixes = [
            # original ducked under the dub (sidechain), then mixed with the dub
            "[0:a]aformat=channel_layouts=stereo,aresample=48000[o];[1:a]aformat=channel_layouts=stereo,aresample=48000,asplit=2[d1][d2];"
            "[o][d1]sidechaincompress=threshold=0.015:ratio=20:attack=15:release=500:makeup=1[duck];"
            "[duck][d2]amix=inputs=2:duration=first:normalize=0[mix]",
            # fallback: constant lower original volume
            f"[0:a]aformat=channel_layouts=stereo,aresample=48000,volume={v}[o];[1:a]aformat=channel_layouts=stereo,aresample=48000[d];"
            "[o][d]amix=inputs=2:duration=first:normalize=0[mix]",
        ]
        burn = self.hardsub and has_video
        tmp = tempfile.mkdtemp(prefix="dub_") if burn else None
        if burn:
            shutil.copy(srt, os.path.join(tmp, "sub.srt"))
            fd = fonts_dir()
            if fd:
                shutil.copytree(fd, os.path.join(tmp, "fonts"))
            self.log("[file] burning the subtitles into the picture (re-encoding the video, this takes a while)...")
        containers = [self.fmt] + (["mkv"] if self.fmt != "mkv" else [])
        try:
            for cont in containers:
                if has_video:
                    ext = cont
                else:
                    ext = "m4a" if cont == "mp4" else "mka"
                mux = f"{base}.dubbed.{ext}"
                for mix in mixes:
                    flt = mix
                    vmap = ["-map", "0:v:0?"] if has_video else []
                    vcodec = ["-c:v", "copy"] if has_video else []
                    if burn:
                        # Encoding=-1: libass picks the base direction per line, so Persian with
                        # English words in it reads right-to-left (the default is left-to-right)
                        style = "FontName=Vazirmatn,FontSize=20,Outline=1,Shadow=0,MarginV=24,Encoding=-1"
                        flt += f";[0:v:0]subtitles=sub.srt:fontsdir=fonts:force_style='{style}'[v]"
                        vmap = ["-map", "[v]"]
                        vcodec = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
                    subs = []
                    if ext in ("mkv", "mka", "mp4"):
                        subs = ["-map", "2:0", "-c:s", "mov_text" if ext == "mp4" else "srt",
                                "-metadata:s:s:0", f"language={tag}"]
                    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", os.path.abspath(self.path),
                           "-i", os.path.abspath(wav), "-i", os.path.abspath(srt), "-filter_complex", flt,
                           *vmap, "-map", "[mix]", "-map", "0:a:0", *subs, *vcodec,
                           "-c:a", "aac", "-b:a", "192k",
                           "-metadata:s:a:0", f"language={tag}", "-metadata:s:a:0", "title=Dub",
                           "-metadata:s:a:1", "title=Original",
                           "-disposition:a:0", "default", "-disposition:a:1", "0"]
                    if ext in ("mp4", "m4a"):
                        cmd += ["-movflags", "+faststart"]
                    cmd.append(mux)
                    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                       creationflags=NOWIN, cwd=tmp)
                    if r.returncode == 0:
                        return mux
                    self.log("[file] mux attempt failed: " + r.stderr.strip()[-300:])
                    try:
                        os.remove(mux)
                    except OSError:
                        pass
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        return None


def main():
    ap = argparse.ArgumentParser(description="Dub a video/audio file with Gemini Live Translate")
    ap.add_argument("file")
    ap.add_argument("--lang", default="fa")
    ap.add_argument("--model", default="gemini-4-live-translate")
    ap.add_argument("--voice")
    ap.add_argument("--style", choices=sorted(dubber.STYLES))
    ap.add_argument("--speed", type=float, default=1.0, help="feed speed (1 = real time, max 2)")
    ap.add_argument("--parallel", type=int, default=3, help="Live sessions at once (1-8, default 3)")
    ap.add_argument("--format", choices=["mkv", "mp4"], default="mkv")
    ap.add_argument("--hardsub", action="store_true", help="burn the subtitles into the video (re-encodes)")
    ap.add_argument("--no-sync", dest="sync", action="store_false", help="don't speed sentences up to stay in sync")
    ap.add_argument("--no-vad", dest="vad", action="store_false")
    ap.add_argument("--gate", type=float, default=100.0)
    ap.add_argument("--out", help="output folder (default: next to the file)")
    ap.add_argument("--no-pron-rules", dest="pronunciation", action="store_false",
                    help="don't add the pronunciation rules to the instructions")
    args = ap.parse_args()
    args.keep_english, args.keep, args.instruction, args.glossary = True, None, None, None
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    files = FileDubber(args.file, args, key, outdir=args.out, speed=args.speed, parallel=args.parallel,
                       fmt=args.format, hardsub=args.hardsub, sync=args.sync).run()
    print("\n".join(files))


if __name__ == "__main__":
    main()
