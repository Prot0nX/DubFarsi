package ir.dubfarsi.live

import android.content.Context
import java.security.MessageDigest
import java.time.Duration
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * Several Gemini API keys used together (port of the Windows app's keypool.py): sessions spread over
 * the keys, a key that hits its rate limit or daily quota rests while the others carry on, a
 * reconnect stays on its own key (a resumption handle only works there), and daily-quota rests are
 * remembered across restarts (hashed, never the key itself).
 */
object KeyPool {
    private const val BURST_COOLDOWN = 45.0     // seconds, doubled on every 429 in a row
    private const val BURST_MAX = 1800.0
    private const val BAD_COOLDOWN = 3600.0

    enum class Kind { BURST, DAILY, BAD }

    private class State {
        var until = 0L          // wall-clock ms the key is usable again
        var why: Kind? = null
        var active = 0
        var last = 0L
        var strikes = 0
    }

    private val states = HashMap<String, State>()
    private var prefs: android.content.SharedPreferences? = null

    @Synchronized
    fun init(ctx: Context) {
        if (prefs != null) return
        prefs = ctx.applicationContext.getSharedPreferences("keystate", Context.MODE_PRIVATE)
    }

    fun parse(text: String?): List<String> =
        (text ?: "").split(Regex("[\\s,;]+")).filter { it.isNotEmpty() }.distinct()

    fun mask(key: String) = if (key.length > 8) "…" + key.takeLast(4) else "…"

    private fun hash(key: String): String =
        MessageDigest.getInstance("SHA-256").digest(key.toByteArray())
            .joinToString("") { "%02x".format(it) }.take(16)

    @Synchronized
    private fun st(key: String): State = states.getOrPut(key) {
        val s = State()
        val saved = prefs?.getLong("daily_" + hash(key), 0L) ?: 0L  // a daily rest from an earlier run
        if (saved > System.currentTimeMillis()) {
            s.until = saved
            s.why = Kind.DAILY
        }
        s
    }

    /** What an error says about the key: a rate limit, a used-up daily quota, a rejected key, or null. */
    fun classify(message: String?, httpCode: Int? = null): Kind? {
        val msg = message ?: ""
        val low = msg.lowercase()
        if (httpCode == 429 || "RESOURCE_EXHAUSTED" in msg || "429" in msg || "quota" in low || "rate limit" in low) {
            return if ("PerDay" in msg || "per day" in low || "daily" in low) Kind.DAILY else Kind.BURST
        }
        if ("location" in low || "region" in low || "country" in low) return null  // network / VPN, not the key
        if ("API key" in msg || "API_KEY" in msg || "PERMISSION_DENIED" in msg ||
            httpCode == 401 || httpCode == 403 || "401" in msg || "403" in msg
        ) return Kind.BAD
        return null
    }

    /** Free-tier daily quotas reset at midnight Pacific time. */
    private fun msToQuotaReset(): Long {
        val now = ZonedDateTime.now(ZoneId.of("America/Los_Angeles"))
        val next = now.plusDays(1).toLocalDate().atStartOfDay(now.zone)
        return maxOf(600_000L, Duration.between(now, next).toMillis() + 60_000L)
    }

    /** The key for a new (re)connect. [prefer]: stay on this key while it is usable. */
    @Synchronized
    fun pick(keys: List<String>, prefer: String? = null): String {
        val now = System.currentTimeMillis()
        val usable = keys.filter { st(it).until <= now }
        val k = if (prefer != null && prefer in usable) prefer else {
            val cand = usable.ifEmpty { listOf(keys.minBy { st(it).until }) }
            cand.minWith(compareBy({ st(it).active }, { st(it).last }))
        }
        val s = st(k)
        s.active++
        s.last = now
        return k
    }

    @Synchronized
    fun release(key: String) {
        val s = st(key)
        if (s.active > 0) s.active--
    }

    /** Record an error for [key]; returns its kind (null = not the key's fault). */
    @Synchronized
    fun fail(key: String, message: String?, httpCode: Int? = null): Kind? {
        val kind = classify(message, httpCode) ?: return null
        val s = st(key)
        if (kind == Kind.BURST) s.strikes++
        val ms = when (kind) {
            Kind.BURST -> (minOf(BURST_MAX, BURST_COOLDOWN * Math.pow(2.0, (s.strikes - 1).toDouble())) * 1000).toLong()
            Kind.DAILY -> msToQuotaReset()
            Kind.BAD -> (BAD_COOLDOWN * 1000).toLong()
        }
        s.until = maxOf(s.until, System.currentTimeMillis() + ms)
        s.why = kind
        if (kind == Kind.DAILY) prefs?.edit()?.putLong("daily_" + hash(key), s.until)?.apply()
        return kind
    }

    /** A request with this key worked: clear its rest. */
    @Synchronized
    fun ok(key: String) {
        val s = st(key)
        s.strikes = 0
        if (s.why != null) {
            if (s.why == Kind.DAILY) prefs?.edit()?.remove("daily_" + hash(key))?.apply()
            s.until = 0L
            s.why = null
        }
    }

    /** Milliseconds until some key is usable (0 when one is usable now). */
    @Synchronized
    fun waitMs(keys: List<String>): Long =
        maxOf(0L, (keys.minOfOrNull { st(it).until } ?: 0L) - System.currentTimeMillis())

    @Synchronized
    fun allBad(keys: List<String>): Boolean {
        val now = System.currentTimeMillis()
        return keys.isNotEmpty() && keys.all { st(it).why == Kind.BAD && st(it).until > now }
    }

    data class Status(val state: String, val untilMs: Long)

    /** "active", "ready", "burst", "daily" or "bad" (+ when a resting key is usable again). */
    @Synchronized
    fun status(key: String): Status {
        val s = st(key)
        val now = System.currentTimeMillis()
        if (s.why != null && s.until > now) return Status(s.why!!.name.lowercase(), s.until)
        return Status(if (s.active > 0) "active" else "ready", 0L)
    }
}
