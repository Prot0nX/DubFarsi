package ir.dubfarsi.live

/** Instructions sent as the session's system instruction (port of dubber.build_config / pronounce.py). */
object Prompts {
    val STYLES = linkedMapOf(
        "natural" to "ترجمه را به فارسی محاوره‌ای روان و طبیعی انجام بده، همان‌طور که یک ایرانی در گفت‌وگوی روزمره حرف می‌زند. جمله‌ها کوتاه و ساده باشند، از ترجمهٔ تحت‌اللفظی پرهیز کن و اصطلاحات را با معادل رایج فارسی برگردان. نام‌ها و اصطلاحات فنی رایج را همان‌گونه که هست نگه دار.",
        "casual" to "ترجمه را به فارسی محاوره‌ای صمیمی و خودمانی انجام بده، مثل صحبت دو دوست با هم. لحن گوینده و احساسش را حفظ کن.",
        "formal" to "ترجمه را به فارسی رسمی، معیار و مؤدبانه انجام بده، با جمله‌بندی دقیق و واژگان درست.",
        "documentary" to "ترجمه را با لحن روایی و گیرای مستند، به فارسی روان و شیوا انجام بده.",
        "concise" to "ترجمه را کوتاه و فشرده انجام بده تا با گوینده هم‌زمان بماند. از حشو و تکرار پرهیز کن و فقط معنی اصلی را برسان.",
    )

    private const val KEEP_FA =
        "نام برنامه‌ها، محصولات، برندها، شرکت‌ها، افراد و مکان‌ها، نام قابلیت‌ها، دکمه‌ها، منوها و دستورها، و اصطلاحات فنی و برنامه‌نویسی (مثل Antigravity، GitHub، Chrome، API، prompt، commit) را هرگز ترجمه نکن و آن‌ها را به همان شکل انگلیسی و با تلفظ درست انگلیسی بگو. فقط جمله‌ها و توضیحات معمولی را به فارسی ترجمه کن."
    private const val KEEP_OTHER =
        "Never translate names of apps, products, brands, companies, people, places, features, buttons, menus or commands, nor technical or programming terms. Keep them exactly as spoken in English; translate only the ordinary sentences around them."

    private const val PRON_FA =
        "تلفظ: فارسی را با تلفظ معیار، روشن و طبیعی بگو. کسرهٔ اضافه را درست و شنیدنی ادا کن " +
            "(مثل «کتابِ من»، «خانهٔ بزرگ») و واژه‌های هم‌نگاشت را از روی معنی جمله درست بخوان " +
            "(مثل کُرد و کَرد، مَرد و مُرد، شِکَر و شُکر). واژه‌های عربی‌تبار را با تلفظ فارسی بگو، نه عربی. " +
            "نام‌ها و واژه‌های انگلیسی را با تلفظ درست و رایج خود انگلیسی بگو، همان‌طور که یک انگلیسی‌زبان می‌گوید، " +
            "نه حرف‌به‌حرف و نه با خواندن فارسی‌شدهٔ املای آن (مثلاً YouTube «یوتیوب»، Python «پایتون»، " +
            "Linux «لینوکس»، Microsoft «مایکروسافت»). سرواژه‌هایی که حرف‌به‌حرف گفته می‌شوند (API، CPU، USB، AI، PDF) " +
            "را حرف‌به‌حرف با نام انگلیسی حرف‌ها بگو (ای‌پی‌آی، سی‌پی‌یو، یو‌اس‌بی، اِی‌آی، پی‌دی‌اف) و آن‌هایی را که " +
            "مثل یک واژه گفته می‌شوند (NASA، JSON) مثل یک واژه. پسوندهای فارسی را بی‌آن‌که تلفظ واژهٔ انگلیسی عوض شود " +
            "به آن بچسبان (مثل «فایل‌ها»، «کامیت کردم»). عددها، تاریخ‌ها، ساعت، درصد، واحدها و پول را کامل و طبیعی " +
            "به فارسی بگو (۲۰۲۵ «دو هزار و بیست و پنج»، ۳٫۵ «سه و نیم»، ۵۰٪ «پنجاه درصد»، ۲۰ دلار «بیست دلار»، " +
            "۵ کیلومتر «پنج کیلومتر») و شمارهٔ نسخه را بخش‌به‌بخش با «نقطه» (Python 3.12 «پایتون سه نقطه دوازده»)."
    private const val PRON_OTHER =
        "Pronunciation: speak clearly with the standard pronunciation of the target language. Say names of people " +
            "and places from the source language with their original pronunciation (e.g. Persian names such as " +
            "Isfahan, Mohammad, Shiraz), not a spelling-based reading. Say English names and terms the way native " +
            "speakers do; spell out letter-by-letter acronyms (API, CPU, USB) by letter names and read word-like ones " +
            "(NASA, JSON) as words. Read numbers, dates, times, percentages, units and money naturally in full, and " +
            "version numbers part by part with 'point' (3.12: 'three point twelve')."

    class Glossary(val keep: List<String>, val pairs: List<Pair<String, String>>, val say: List<Pair<String, String>>)

    /** Lines "term = equivalent": empty equivalent = never translate, "~x" = pronunciation hint, else a fixed translation. */
    fun parseGlossary(text: String): Glossary {
        val keep = ArrayList<String>()
        val pairs = ArrayList<Pair<String, String>>()
        val say = ArrayList<Pair<String, String>>()
        val seen = HashSet<String>()
        for (line in text.lines()) {
            val i = line.indexOf('=')
            val term = (if (i >= 0) line.substring(0, i) else line).trim()
            val eq = (if (i >= 0) line.substring(i + 1) else "").trim()
            if (term.isEmpty() || !seen.add(term.lowercase())) continue
            when {
                eq.startsWith("~") && eq.drop(1).trim().isNotEmpty() -> say.add(term to eq.drop(1).trim())
                eq.isEmpty() || eq.startsWith("~") -> keep.add(term)
                else -> pairs.add(term to eq)
            }
        }
        return Glossary(keep, pairs, say)
    }

    fun systemInstruction(s: Settings): String {
        val fa = s.lang == "fa"
        val parts = ArrayList<String>()
        if (s.keepEnglish) parts.add(if (fa) KEEP_FA else KEEP_OTHER)
        val g = parseGlossary(s.glossary)
        if (g.keep.isNotEmpty()) {
            val words = g.keep.joinToString(", ")
            parts.add(
                if (fa) "این واژه‌ها را هرگز ترجمه نکن و همین‌طور انگلیسی، با تلفظ درست انگلیسی، بگو: $words."
                else "Never translate these terms, say them exactly as written: $words."
            )
        }
        if (g.pairs.isNotEmpty()) {
            parts.add(
                if (fa) "این معادل‌ها را همیشه رعایت کن: " + g.pairs.joinToString("؛ ") { "«${it.first}» را «${it.second}» بگو" } + "."
                else "Always use these translations: " + g.pairs.joinToString("; ") { "\"${it.first}\" -> \"${it.second}\"" } + "."
            )
        }
        if (g.say.isNotEmpty()) {
            parts.add(
                if (fa) "این واژه‌ها را ترجمه نکن و دقیقاً این‌طور تلفظ کن: " + g.say.joinToString("؛ ") { "«${it.first}» را «${it.second}» بگو" } + "."
                else "Do not translate these terms; pronounce them exactly like this: " + g.say.joinToString("; ") { "\"${it.first}\" sounds like \"${it.second}\"" } + "."
            )
        }
        if (s.pronunciation) parts.add(if (fa) PRON_FA else PRON_OTHER)
        if (fa) STYLES[s.style]?.let { parts.add(it) }
        if (s.instruction.isNotBlank()) parts.add(s.instruction.trim())
        return parts.joinToString(" ").trim()
    }
}
