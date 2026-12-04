package ir.dubfarsi.live

import android.util.Base64
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** One Gemini Live (BidiGenerateContent) websocket session. */
class LiveSession(
    private val key: String,
    private val settings: Settings?,        // null = a bare connection (key test)
    private val resumeHandle: String?,
    private val useResume: Boolean,
    private val cb: Callbacks,
) {
    interface Callbacks {
        fun onReady() {}
        fun onAudio(pcm24k: ByteArray) {}
        fun onInputText(t: String) {}
        fun onOutputText(t: String) {}
        fun onTurnComplete() {}
        fun onInterrupted() {}
        fun onHandle(handle: String) {}
        fun onGoAway() {}
        /** The session is over. [error] is null for a normal close; [httpCode] is set for a rejected handshake. */
        fun onEnd(error: String?, httpCode: Int?, wasReady: Boolean) {}
    }

    @Volatile private var ws: WebSocket? = null
    @Volatile var ready = false
        private set
    @Volatile private var ended = false

    private fun setupJson(): String {
        val s = settings
        val gen = JSONObject().put("responseModalities", JSONArray().put("AUDIO"))
        val lang = s?.lang ?: "fa"
        gen.put("translationConfig", JSONObject().put("targetLanguageCode", lang).put("echoTargetLanguage", false))
        if (s != null && s.voice.isNotEmpty()) {
            gen.put(
                "speechConfig", JSONObject().put(
                    "voiceConfig", JSONObject().put("prebuiltVoiceConfig", JSONObject().put("voiceName", s.voice))
                )
            )
        }
        val setup = JSONObject()
            .put("model", "models/" + Settings.MODEL)
            .put("generationConfig", gen)
        if (s != null) {
            val text = Prompts.systemInstruction(s)
            if (text.isNotEmpty()) {
                setup.put(
                    "systemInstruction",
                    JSONObject().put("parts", JSONArray().put(JSONObject().put("text", text))).put("role", "user")
                )
            }
            if (useResume) {
                setup.put("sessionResumption", JSONObject().apply { if (!resumeHandle.isNullOrEmpty()) put("handle", resumeHandle) })
                setup.put("contextWindowCompression", JSONObject().put("slidingWindow", JSONObject()))
            }
            setup.put("inputAudioTranscription", JSONObject())
            setup.put("outputAudioTranscription", JSONObject())
        }
        return JSONObject().put("setup", setup).toString()
    }

    fun connect() {
        val url = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta." +
            "GenerativeService.BidiGenerateContent?key=$key"
        ws = http.newWebSocket(Request.Builder().url(url).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(setupJson())
            }

            override fun onMessage(webSocket: WebSocket, text: String) = handle(text)
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = handle(bytes.utf8())

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
                finish(if (code == 1000 && reason.isEmpty()) null else "closed $code $reason", null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                finish(if (code == 1000 && reason.isEmpty()) null else "closed $code $reason", null)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                val body = try { response?.body?.string()?.take(300) } catch (_: Exception) { null }
                finish("${t.javaClass.simpleName}: ${t.message ?: ""} ${body ?: ""}".trim(), response?.code)
            }
        })
    }

    private fun finish(error: String?, httpCode: Int?) {
        if (ended) return
        ended = true
        val wasReady = ready
        ready = false
        cb.onEnd(error, httpCode, wasReady)
    }

    private fun handle(raw: String) {
        val m = try { JSONObject(raw) } catch (_: Exception) { return }
        if (m.has("setupComplete")) {
            ready = true
            cb.onReady()
        }
        m.optJSONObject("sessionResumptionUpdate")?.let {
            val h = it.optString("newHandle")
            if (it.optBoolean("resumable") && h.isNotEmpty()) cb.onHandle(h)
        }
        if (m.has("goAway")) cb.onGoAway()
        val sc = m.optJSONObject("serverContent") ?: return
        if (sc.optBoolean("interrupted")) cb.onInterrupted()
        sc.optJSONObject("modelTurn")?.optJSONArray("parts")?.let { parts ->
            for (i in 0 until parts.length()) {
                val data = parts.optJSONObject(i)?.optJSONObject("inlineData")?.optString("data") ?: continue
                if (data.isNotEmpty()) cb.onAudio(Base64.decode(data, Base64.DEFAULT))
            }
        }
        sc.optJSONObject("inputTranscription")?.optString("text")?.takeIf { it.isNotEmpty() }?.let(cb::onInputText)
        sc.optJSONObject("outputTranscription")?.optString("text")?.takeIf { it.isNotEmpty() }?.let(cb::onOutputText)
        if (sc.optBoolean("turnComplete")) cb.onTurnComplete()
    }

    fun sendAudio(pcm16k: ByteArray) {
        if (!ready) return
        val msg = JSONObject().put(
            "realtimeInput", JSONObject().put(
                "audio", JSONObject()
                    .put("data", Base64.encodeToString(pcm16k, Base64.NO_WRAP))
                    .put("mimeType", "audio/pcm;rate=16000")
            )
        )
        ws?.send(msg.toString())
    }

    fun sendStreamEnd() {
        if (ready) ws?.send("{\"realtimeInput\":{\"audioStreamEnd\":true}}")
    }

    fun close() {
        ws?.close(1000, null)
        finish(null, null)
    }

    companion object {
        private val http = OkHttpClient.Builder()
            .readTimeout(0, TimeUnit.MILLISECONDS)   // a live session is open-ended
            .pingInterval(20, TimeUnit.SECONDS)
            .build()
    }
}
