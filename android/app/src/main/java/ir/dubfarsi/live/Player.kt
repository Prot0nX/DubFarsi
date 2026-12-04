package ir.dubfarsi.live

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.PlaybackParams
import android.os.SystemClock
import java.util.concurrent.LinkedBlockingQueue
import kotlin.math.sqrt

/**
 * Plays the dub (24 kHz mono PCM16). The model streams silence in real time between sentences; queued,
 * it would push every next sentence later and later, so only a short pause is kept and the rest dropped.
 */
class Player {
    companion object {
        const val RATE = 24000
        const val PAUSE_KEEP = 0.25     // seconds of silence kept per pause (natural breathing room)
        const val PAUSE_BEHIND = 0.1    // ... when playback is already behind
        const val SPEECH_RMS = 60.0     // below this a chunk is silence
        const val TARGET_RMS = 4500.0   // loudness the voice is brought up to
        const val MAX_BOOST = 3.0f
        const val KNEE = 22000          // soft limiter starts here
    }

    private val q = LinkedBlockingQueue<ByteArray>()
    private val track: AudioTrack
    @Volatile private var run = true
    @Volatile var gain = 1.0f            // 0..2
    @Volatile var muted = false
    @Volatile var autoCatchUp = true     // play faster while a backlog exists
    @Volatile var boost = true           // even out the voice loudness and raise it
    private var agc = 1.0f               // the automatic gain currently applied
    @Volatile var speed = 1.0f
        private set
    private var levelRaw = 0f
    private var levelAt = 0L

    /** 0..1 loudness of the dub (smoothed, decays with time), for the UI meter */
    val level: Float get() = levelRaw * Math.pow(0.85, (SystemClock.elapsedRealtime() - levelAt) / 50.0).toFloat()
    @Volatile var lastAudible = 0L       // SystemClock.elapsedRealtime() of the last spoken chunk
        private set
    @Volatile var trimmed = 0.0          // seconds of streamed silence dropped instead of queued
        private set
    private var gap = Double.POSITIVE_INFINITY   // silence queued since the dub last spoke

    private val lock = Any()
    private var queuedSecs = 0.0

    /** seconds of dub audio waiting to be played */
    val queued: Double get() = synchronized(lock) { queuedSecs }

    init {
        val min = AudioTrack.getMinBufferSize(RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        track = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
            )
            .setAudioFormat(
                AudioFormat.Builder().setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build()
            )
            .setBufferSizeInBytes(maxOf(min, RATE * 2 / 5))   // ~0.4 s device buffer
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        track.play()
        Thread(::worker, "dub-player").apply { isDaemon = true }.start()
    }

    private fun worker() {
        while (run) {
            val data = q.poll(200, java.util.concurrent.TimeUnit.MILLISECONDS) ?: continue
            val secs = data.size / 2.0 / RATE
            adaptSpeed()
            val out = if (muted || boost || gain != 1.0f) process(data) else data
            track.write(out, 0, out.size)
            synchronized(lock) { queuedSecs = maxOf(0.0, queuedSecs - secs) }
        }
    }

    /** Catch up when the dub falls behind: time-stretch playback (pitch kept) while a backlog exists. */
    private fun adaptSpeed() {
        val b = queued
        var want = speed
        if (!autoCatchUp) want = 1.0f
        else if (b > 1.5) want = 1.3f
        else if (b > 0.9) want = 1.15f
        else if (b < 0.35) want = 1.0f
        if (want != speed) {
            try {
                track.playbackParams = PlaybackParams().setSpeed(want).setPitch(1.0f)
                speed = want
            } catch (_: Exception) {   // a device that cannot time-stretch: stay at normal speed
                autoCatchUp = false
                speed = 1.0f
            }
        }
    }

    /**
     * Volume, plus (with [boost]) an automatic gain that brings quiet speech up to a steady loudness, with a soft
     * limiter so the louder voice does not crackle. Silence does not move the gain.
     */
    private fun process(data: ByteArray): ByteArray {
        if (boost) {
            val r = rms(data)
            if (r > 300) {
                val want = (TARGET_RMS / r).toFloat().coerceIn(1f, MAX_BOOST)
                agc += (want - agc) * (if (want < agc) 0.5f else 0.15f)   // down fast (no clipping), up slowly
            }
        }
        val g = if (muted) 0f else gain * (if (boost) agc else 1f)
        val out = ByteArray(data.size)
        var i = 0
        while (i + 1 < data.size) {
            val s = ((data[i].toInt() and 0xFF) or (data[i + 1].toInt() shl 8)).toShort().toInt()
            var v = (s * g).toInt()
            if (v > KNEE) v = KNEE + (v - KNEE) / 4 else if (v < -KNEE) v = -KNEE + (v + KNEE) / 4
            v = v.coerceIn(-32768, 32767)
            out[i] = v.toByte()
            out[i + 1] = (v shr 8).toByte()
            i += 2
        }
        return out
    }

    private fun rms(data: ByteArray): Double {
        var sum = 0.0
        var n = 0
        var i = 0
        while (i + 1 < data.size) {
            val s = ((data[i].toInt() and 0xFF) or (data[i + 1].toInt() shl 8)).toShort().toDouble()
            sum += s * s
            n++
            i += 2
        }
        return if (n == 0) 0.0 else sqrt(sum / n)
    }

    /** Queue a chunk the model sent. Returns true if it was spoken (not silence). */
    fun play(data: ByteArray): Boolean {
        val secs = data.size / 2.0 / RATE
        val r = rms(data)
        levelRaw = maxOf((r / 4000.0).toFloat().coerceAtMost(1f), level)
        levelAt = SystemClock.elapsedRealtime()
        val audible = r >= SPEECH_RMS
        if (audible) {
            gap = 0.0
            lastAudible = SystemClock.elapsedRealtime()
        } else {
            val keep = if (queued > 0.5) PAUSE_BEHIND else PAUSE_KEEP
            if (gap >= keep) {
                trimmed += secs
                return false
            }
            gap += secs
        }
        synchronized(lock) { queuedSecs += secs }
        q.put(data)
        return audible
    }

    /** True while the dub is (or was just) speaking: used to keep sending the tail of the source audio. */
    fun active(): Boolean = SystemClock.elapsedRealtime() - lastAudible < 400 + (queued * 1000).toLong()

    fun flush() {
        gap = Double.POSITIVE_INFINITY
        q.clear()
        synchronized(lock) { queuedSecs = 0.0 }
        try { track.pause(); track.flush(); track.play() } catch (_: IllegalStateException) {}
    }

    fun close() {
        run = false
        try { track.stop() } catch (_: IllegalStateException) {}
        track.release()
    }
}
