package ir.dubfarsi.live

import android.content.Context
import android.media.projection.MediaProjection
import android.os.SystemClock
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.math.sqrt

/**
 * The dubbing pipeline (port of dubber.py): audio source -> speech gate -> Gemini Live Translate -> dub
 * playback, reconnecting with session resumption and spreading sessions over the API keys.
 * The UI polls the public state (it is cheap) instead of subscribing.
 */
object Engine {
    // -------- tuning (same meaning as the Windows app)
    private const val HANGOVER_MS = 1000L        // keep sending this long after speech stops
    private const val PREROLL_MS = 300L          // audio kept from just before speech starts
    private const val DUB_TAIL_QUIET_MS = 1500L  // after speech keep sending until the dub has been quiet this long...
    private const val DUB_TAIL_MAX_MS = 8000L    // ...but at most this long after the speaker stopped

    class Turn(var src: String = "", var dst: String = "")

    enum class Status { IDLE, STARTING, LIVE, STOPPING }

    // -------- state read by the UI
    @Volatile var status = Status.IDLE
        private set
    @Volatile var lagSec: Double? = null
        private set
    @Volatile var sentSecs = 0.0
        private set
    @Volatile var recvSecs = 0.0
        private set
    @Volatile var currentKey: String? = null
        private set
    val queuedSecs: Double get() = player?.queued ?: 0.0
    val playSpeed: Float get() = player?.speed ?: 1f
    private var inRaw = 0f
    private var inAt = 0L

    /** 0..1 loudness of the captured sound (decays with time), for the UI meter */
    val inLevel: Float get() = inRaw * Math.pow(0.85, (SystemClock.elapsedRealtime() - inAt) / 50.0).toFloat()
    val outLevel: Float get() = player?.level ?: 0f
    @Volatile var muted = false
        private set
    @Volatile var version = 0                    // bumped when the transcript changes
        private set
    val turns = CopyOnWriteArrayList<Turn>()
    val log = CopyOnWriteArrayList<String>()
    @Volatile var onFinished: (() -> Unit)? = null

    private var scope: CoroutineScope? = null
    private var job: Job? = null
    private var source: AudioSource? = null
    private var player: Player? = null
    private var projection: MediaProjection? = null
    @Volatile private var cur = Turn()

    fun say(msg: String) {
        log.add(msg)
        while (log.size > 200) log.removeAt(0)
    }

    fun setVolume(percent: Int) {
        player?.gain = percent / 100f
    }

    fun setMuted(m: Boolean) {
        muted = m
        player?.muted = m
    }

    fun setAutoCatchUp(on: Boolean) {
        player?.autoCatchUp = on
    }

    @Volatile private var duckOn = true
    @Volatile private var ducked = false     // other apps are being faded down right now
    private var ducker: Ducker? = null

    fun setDuck(on: Boolean) {
        duckOn = on
    }

    fun setBoost(on: Boolean) {
        player?.boost = on
    }

    /** Drop the dub that is waiting in the queue and go back to live. */
    fun catchUp() {
        player?.flush()
    }

    fun clearTranscript() {
        turns.clear()
        cur = Turn()
        version++
    }

    /** (source, dub) of every turn including the one in progress */
    fun snapshot(): List<Pair<String, String>> = (turns + cur).map { it.src to it.dst }

    fun transcriptText(): String = buildString {
        for (t in turns + cur) {
            if (t.src.isNotBlank()) appendLine(t.src.trim())
            if (t.dst.isNotBlank()) appendLine(t.dst.trim())
            if (t.src.isNotBlank() || t.dst.isNotBlank()) appendLine()
        }
    }.trim()

    // ------------------------------------------------------------------ start / stop
    /** [proj] is null for the microphone. Returns false when the audio capture could not be opened. */
    fun start(ctx: Context, s: Settings, proj: MediaProjection?): Boolean {
        if (status != Status.IDLE) return true
        KeyPool.init(ctx)
        status = Status.STARTING
        lagSec = null
        sentSecs = 0.0
        recvSecs = 0.0
        projection = proj
        val chan = Channel<ByteArray>(50, BufferOverflow.DROP_OLDEST)   // ~2.5 s; older audio is dropped, not queued
        val p = Player().also { it.gain = s.dubVolume / 100f; it.muted = muted; it.autoCatchUp = s.autoCatchUp; it.boost = s.boost }
        duckOn = s.duck
        val d = Ducker(ctx.applicationContext)
        ducker = d
        player = p
        inRaw = 0f
        val src = AudioSource(proj) { raw ->
            // other apps are faded down while the dub speaks, so what is captured is quieter: raise it back for the model
            val it = if (ducked) amplify(raw, 2.5f) else raw
            inRaw = maxOf((rms(it) / 4000.0).toFloat().coerceAtMost(1f), inLevel)
            inAt = SystemClock.elapsedRealtime()
            chan.trySend(it)
        }
        if (!src.start()) {
            p.close()
            player = null
            projection?.stop()
            projection = null
            status = Status.IDLE
            return false
        }
        source = src
        val sc = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        scope = sc
        sc.launch {   // fade other apps down while the dub speaks, back up shortly after it stops
            var lastSpeak = 0L
            while (true) {
                delay(100)
                val now = SystemClock.elapsedRealtime()
                if (p.active() && !muted) lastSpeak = now
                if (duckOn && lastSpeak > 0 && now - lastSpeak < 900) {
                    if (!d.held) d.duck()
                    ducked = d.held
                } else {
                    if (d.held) d.release()
                    ducked = false
                }
            }
        }
        job = sc.launch {
            try {
                keepConnected(s, chan, p)
            } finally {
                cleanup()
                onFinished?.invoke()
            }
        }
        return true
    }

    fun stop() {
        if (status == Status.IDLE) return
        status = Status.STOPPING
        scope?.cancel()
    }

    private fun amplify(b: ByteArray, g: Float): ByteArray {
        val out = ByteArray(b.size)
        var i = 0
        while (i + 1 < b.size) {
            val v = (((b[i].toInt() and 0xFF) or (b[i + 1].toInt() shl 8)).toShort() * g).toInt().coerceIn(-32768, 32767)
            out[i] = v.toByte()
            out[i + 1] = (v shr 8).toByte()
            i += 2
        }
        return out
    }

    private fun cleanup() {
        ducker?.release(); ducker = null; ducked = false
        source?.stop(); source = null
        player?.close(); player = null
        try { projection?.stop() } catch (_: Exception) {}
        projection = null
        currentKey = null
        inRaw = 0f
        scope = null
        job = null
        status = Status.IDLE
    }

    // ------------------------------------------------------------------ the session loop
    private class End(val error: String?, val http: Int?, val wasReady: Boolean)

    private fun rms(b: ByteArray): Double {
        var sum = 0.0
        var n = 0
        var i = 0
        while (i + 1 < b.size) {
            val v = ((b[i].toInt() and 0xFF) or (b[i + 1].toInt() shl 8)).toShort().toDouble()
            sum += v * v; n++; i += 2
        }
        return if (n == 0) 0.0 else sqrt(sum / n)
    }

    private suspend fun keepConnected(s: Settings, chan: Channel<ByteArray>, player: Player) {
        val keys = s.keys
        val ctx = appCtx
        var backoff = 0L
        var handle: String? = null
        var resumeOk = true
        var curKey: String? = null
        while (true) {
            if (keys.size > 1 && KeyPool.waitMs(keys) > 0) {   // every key is resting: wait for the first one
                say(ctx.getString(R.string.log_all_resting))
                delay(minOf(KeyPool.waitMs(keys), 15_000))
            }
            val key = KeyPool.pick(keys, curKey)
            if (curKey != null && key != curKey) {
                handle = null    // a resumption handle only resumes on the key (project) that made it
                say(ctx.getString(R.string.log_switched, KeyPool.mask(key)))
            }
            curKey = key
            currentKey = key
            val ended = CompletableDeferred<End>()
            val readyDef = CompletableDeferred<Unit>()
            var dubLast = 0L
            var onset: Long? = null
            val session = LiveSession(key, s, handle, resumeOk, object : LiveSession.Callbacks {
                override fun onReady() {
                    readyDef.complete(Unit)
                    if (status == Status.STARTING) status = Status.LIVE
                }

                override fun onAudio(pcm24k: ByteArray) {
                    recvSecs += pcm24k.size / 2.0 / Player.RATE
                    if (player.play(pcm24k)) {
                        dubLast = SystemClock.elapsedRealtime()
                        onset?.let { lagSec = (dubLast - it) / 1000.0; onset = null }
                    }
                }

                override fun onInputText(t: String) { cur.src += t; version++ }
                override fun onOutputText(t: String) {
                    dubLast = SystemClock.elapsedRealtime()
                    cur.dst += if (s.lang == "fa") normalizeFa(t) else t
                    version++
                }

                override fun onTurnComplete() {
                    if (cur.src.isNotBlank() || cur.dst.isNotBlank()) { turns.add(cur); cur = Turn(); version++ }
                }

                override fun onInterrupted() = player.flush()
                override fun onHandle(handle2: String) { handle = handle2 }
                override fun onGoAway() { ended.complete(End(null, null, true)) }
                override fun onEnd(error: String?, httpCode: Int?, wasReady: Boolean) {
                    ended.complete(End(error, httpCode, wasReady))
                }
            })
            session.connect()

            // the sender: speech gate with pre-roll, hangover and the dub tail (as in dubber.sender)
            val base = doubleArrayOf(200.0, 100.0, 55.0)[s.sensitivity.coerceIn(0, 2)]   // low / normal / high sensitivity
            val gateRms = if (s.source == "mic") base * 2.5 else base
            val sender = scope!!.launch {
                readyDef.await()
                say(ctx.getString(R.string.log_connected, KeyPool.mask(key)) + if (handle != null) " ↻" else "")
                var lastVoice = Long.MIN_VALUE / 2
                var streamEnded = true
                val pre = ArrayDeque<Pair<Long, ByteArray>>()
                for (pcm in chan) {
                    val now = SystemClock.elapsedRealtime()
                    if (rms(pcm) >= gateRms) lastVoice = now
                    val quiet = now - lastVoice
                    val dubBusy = now - dubLast < DUB_TAIL_QUIET_MS && quiet < DUB_TAIL_MAX_MS
                    if (quiet > HANGOVER_MS && !dubBusy) {   // silence / music / noise: stop sending (saves cost)
                        pre.addLast(now to pcm)
                        while (pre.isNotEmpty() && now - pre.first().first > PREROLL_MS) pre.removeFirst()
                        if (!streamEnded) { session.sendStreamEnd(); streamEnded = true }
                        continue
                    }
                    if (streamEnded) {
                        if (onset == null) onset = now
                        for ((_, p) in pre) { session.sendAudio(p); sentSecs += p.size / 2.0 / AudioSource.RATE }
                        pre.clear()
                    }
                    streamEnded = false
                    session.sendAudio(pcm)
                    sentSecs += pcm.size / 2.0 / AudioSource.RATE
                }
            }

            val end = try {
                ended.await()
            } finally {
                sender.cancel()
                session.close()
                KeyPool.release(key)
            }
            if (status == Status.STOPPING) return

            // ---- what happened to the key?
            if (end.error == null && end.wasReady) {     // GoAway / normal close: reconnect and resume at once
                KeyPool.ok(key)
                backoff = 0
                continue
            }
            val reason = end.error ?: "closed before the session was ready"
            say("[session ended] ${reason.take(200)}")
            val kind = KeyPool.fail(key, reason, end.http)
            if (kind == KeyPool.Kind.BAD) {
                if (KeyPool.allBad(keys)) { say(ctx.getString(R.string.log_rejected)); return }
                continue                                 // another key is still valid
            }
            if (end.wasReady && kind == null) KeyPool.ok(key)   // it worked until now: a network drop
            if (!end.wasReady) {
                if (handle != null) handle = null        // an expired / rejected handle: start fresh
                else if (resumeOk && reason.contains("INVALID_ARGUMENT")) resumeOk = false  // server dislikes resumption
            }
            backoff = if (kind != null && keys.size > 1 && KeyPool.waitMs(keys) == 0L) 200 else
                minOf(maxOf(backoff, 500) * 2, 15_000)
            delay(backoff)
        }
    }

    // ------------------------------------------------------------------ helpers
    lateinit var appCtx: Context

    /** Arabic letter forms -> Persian ones (ي ك ى -> ی ک ی) and no tatweel, for streamed fragments. */
    private fun normalizeFa(t: String) = t.replace('ي', 'ی').replace('ك', 'ک')
        .replace('ى', 'ی').replace("ـ", "")

    /** Opens a bare session with [key]; returns an error text, or null when it works (and its time). */
    suspend fun testKey(key: String): Pair<String?, Double> {
        val result = CompletableDeferred<String>()          // "" = the session opened, else the error
        val t0 = SystemClock.elapsedRealtime()
        val ss = LiveSession(key, null, null, false, object : LiveSession.Callbacks {
            override fun onReady() { result.complete("") }
            override fun onEnd(error: String?, httpCode: Int?, wasReady: Boolean) {
                if (!wasReady) result.complete((error ?: "closed") + (httpCode?.let { " (HTTP $it)" } ?: ""))
            }
        })
        ss.connect()
        val got = withTimeoutOrNull(15_000) { result.await() }
        val err: String? = when (got) {
            null -> "timed out (network / VPN?)"
            "" -> null
            else -> got
        }
        ss.close()
        val secs = (SystemClock.elapsedRealtime() - t0) / 1000.0
        if (err == null) KeyPool.ok(key) else KeyPool.fail(key, err, Regex("HTTP (\\d+)").find(err)?.groupValues?.get(1)?.toInt())
        return err to secs
    }
}
