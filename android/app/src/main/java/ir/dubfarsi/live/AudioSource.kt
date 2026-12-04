package ir.dubfarsi.live

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.projection.MediaProjection
import android.os.Process

/**
 * Captures 16 kHz mono PCM16 in 50 ms chunks: either the sound other apps are playing (needs a
 * MediaProjection grant; this app's own dub is excluded so it is not translated again) or the microphone.
 */
class AudioSource(private val projection: MediaProjection?, private val onChunk: (ByteArray) -> Unit) {
    companion object {
        const val RATE = 16000
        const val CHUNK = RATE / 20 * 2     // 50 ms of PCM16 mono, in bytes
    }

    private var rec: AudioRecord? = null
    @Volatile private var run = false
    private var thread: Thread? = null
    private var decimate = 1                // >1: the device was opened at RATE * decimate, averaged down

    @SuppressLint("MissingPermission")  // the caller checks RECORD_AUDIO before starting
    private fun open(rate: Int): AudioRecord? {
        val fmt = AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
            .setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_IN_MONO).build()
        val minBuf = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val buf = maxOf(minBuf, rate * 2 / 5)
        val b = AudioRecord.Builder().setAudioFormat(fmt).setBufferSizeInBytes(buf)
        if (projection != null) {
            val cfg = AudioPlaybackCaptureConfiguration.Builder(projection)
                .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                .addMatchingUsage(AudioAttributes.USAGE_GAME)
                .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                .excludeUid(Process.myUid())
                .build()
            b.setAudioPlaybackCaptureConfig(cfg)
        } else {
            b.setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
        }
        return try {
            b.build().takeIf { it.state == AudioRecord.STATE_INITIALIZED }
        } catch (_: Exception) {
            null
        }
    }

    /** Returns false when no capture could be opened. */
    fun start(): Boolean {
        var r = open(RATE)
        if (r == null) {          // some devices only capture at their native rate
            r = open(RATE * 3)
            if (r != null) decimate = 3
        }
        rec = r ?: return false
        r.startRecording()
        run = true
        thread = Thread({
            val raw = ByteArray(CHUNK * decimate)
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
            while (run) {
                var got = 0
                while (got < raw.size && run) {
                    val n = r.read(raw, got, raw.size - got)
                    if (n <= 0) break
                    got += n
                }
                if (got < raw.size) {
                    if (!run) break
                    continue
                }
                onChunk(if (decimate == 1) raw.copyOf() else downsample(raw))
            }
        }, "dub-capture").apply { isDaemon = true; start() }
        return true
    }

    private fun downsample(raw: ByteArray): ByteArray {
        val out = ByteArray(CHUNK)
        var o = 0
        var i = 0
        while (o + 1 < CHUNK) {
            var sum = 0
            for (k in 0 until decimate) {
                val j = i + k * 2
                sum += ((raw[j].toInt() and 0xFF) or (raw[j + 1].toInt() shl 8)).toShort().toInt()
            }
            val v = sum / decimate
            out[o] = v.toByte()
            out[o + 1] = (v shr 8).toByte()
            o += 2
            i += decimate * 2
        }
        return out
    }

    fun stop() {
        run = false
        try { rec?.stop() } catch (_: IllegalStateException) {}
        thread?.join(500)
        rec?.release()
        rec = null
    }
}
