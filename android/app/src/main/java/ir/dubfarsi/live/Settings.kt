package ir.dubfarsi.live

import android.content.Context

data class Settings(
    var keys: List<String> = emptyList(),
    var lang: String = "fa",
    var style: String = "natural",
    var voice: String = "",
    var keepEnglish: Boolean = true,
    var pronunciation: Boolean = true,
    var source: String = "system",      // "system" = sound playing on the phone, "mic" = microphone
    var dubVolume: Int = 100,           // percent
    var instruction: String = "",
    var glossary: String = "",
    var sensitivity: Int = 1,           // speech detection: 0 low, 1 normal, 2 high
    var autoCatchUp: Boolean = true,    // play faster while the dub queue is long
    var duck: Boolean = true,           // lower other apps' sound while the dub speaks
    var boost: Boolean = true,          // even out and boost the dub's loudness
) {
    fun save(ctx: Context) {
        ctx.getSharedPreferences("settings", Context.MODE_PRIVATE).edit()
            .putString("keys", keys.joinToString("\n"))
            .putString("lang", lang).putString("style", style).putString("voice", voice)
            .putBoolean("keepEnglish", keepEnglish).putBoolean("pronunciation", pronunciation)
            .putString("source", source).putInt("dubVolume", dubVolume)
            .putString("instruction", instruction).putString("glossary", glossary)
            .putInt("sensitivity", sensitivity).putBoolean("autoCatchUp", autoCatchUp)
            .putBoolean("duck", duck).putBoolean("boost", boost)
            .apply()
    }

    companion object {
        const val MODEL = "gemini-4-live-translate"

        /** target language code -> English name (shown next to the native name in the picker) */
        val LANGS = linkedMapOf(
            "fa" to "فارسی", "en" to "English", "ar" to "العربية", "tr" to "Türkçe", "ru" to "Русский",
            "fr" to "Français", "de" to "Deutsch", "es" to "Español", "hi" to "हिन्दी", "ur" to "اردو",
            "zh" to "中文", "ja" to "日本語",
        )

        val VOICES = listOf(
            "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
            "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
            "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird",
            "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
        )

        fun load(ctx: Context): Settings {
            val p = ctx.getSharedPreferences("settings", Context.MODE_PRIVATE)
            return Settings(
                keys = KeyPool.parse(p.getString("keys", "")),
                lang = p.getString("lang", "fa") ?: "fa",
                style = p.getString("style", "natural") ?: "natural",
                voice = p.getString("voice", "") ?: "",
                keepEnglish = p.getBoolean("keepEnglish", true),
                pronunciation = p.getBoolean("pronunciation", true),
                source = p.getString("source", "system") ?: "system",
                dubVolume = p.getInt("dubVolume", 100),
                instruction = p.getString("instruction", "") ?: "",
                glossary = p.getString("glossary", "") ?: "",
                sensitivity = p.getInt("sensitivity", 1),
                autoCatchUp = p.getBoolean("autoCatchUp", true),
                duck = p.getBoolean("duck", true),
                boost = p.getBoolean("boost", true),
            )
        }
    }
}
