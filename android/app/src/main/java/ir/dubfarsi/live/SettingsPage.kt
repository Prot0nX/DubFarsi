package ir.dubfarsi.live

import android.view.View
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat

/** Everything that is set once and left alone: voice, tone, rules, sensitivity, glossary, language. */
class SettingsPage(private val host: MainActivity) : Page {
    private val ui = host.ui
    private val settings get() = host.settings

    private lateinit var langRow: View
    private lateinit var styleRow: View

    private fun styleLabel(key: String) = when (key) {
        "natural" -> host.getString(R.string.style_natural)
        "casual" -> host.getString(R.string.style_casual)
        "formal" -> host.getString(R.string.style_formal)
        "documentary" -> host.getString(R.string.style_documentary)
        "concise" -> host.getString(R.string.style_concise)
        else -> host.getString(R.string.style_none)
    }

    private fun sensLabel(v: Int) = host.getString(listOf(R.string.sens_low, R.string.sens_normal, R.string.sens_high)[v.coerceIn(0, 2)])

    private fun uiLangLabel(): String {
        val tag = AppCompatDelegate.getApplicationLocales().toLanguageTags()
        return when {
            tag.startsWith("fa") -> "فارسی"
            tag.startsWith("en") -> "English"
            else -> host.getString(R.string.lang_system)
        }
    }

    override val view: View = ui.col(16) {
        // ---------------------------------------------------------------- dubbing
        addView(ui.section(host.getString(R.string.sec_dub)))
        addView(ui.card {
            langRow = ui.pickerRow(host.getString(R.string.target_lang), { Settings.LANGS[settings.lang] ?: settings.lang }) { done ->
                host.chooseLanguage { done() }
            }
            addView(langRow)

            styleRow = ui.pickerRow(host.getString(R.string.style), { styleLabel(settings.style) }) { done ->
                val keys = listOf("") + Prompts.STYLES.keys
                host.choose(host.getString(R.string.style), keys.map { styleLabel(it) }, keys.indexOf(settings.style)) {
                    settings.style = keys[it]; settings.save(host); done()
                }
            }
            addView(styleRow)

            addView(ui.pickerRow(host.getString(R.string.voice), { settings.voice.ifEmpty { host.getString(R.string.voice_default) } }) { done ->
                val voices = listOf("") + Settings.VOICES
                host.choose(host.getString(R.string.voice), voices.map { it.ifEmpty { host.getString(R.string.voice_default) } },
                    voices.indexOf(settings.voice)) { settings.voice = voices[it]; settings.save(host); done() }
            })
            addView(ui.switchRow(host.getString(R.string.keep_english), host.getString(R.string.keep_english_desc), settings.keepEnglish) {
                settings.keepEnglish = it; settings.save(host)
            })
            addView(ui.switchRow(host.getString(R.string.pron_rules), host.getString(R.string.pron_rules_desc), settings.pronunciation) {
                settings.pronunciation = it; settings.save(host)
            })
        })

        // ---------------------------------------------------------------- audio & performance
        addView(ui.section(host.getString(R.string.sec_audio)))
        addView(ui.card {
            addView(ui.switchRow(host.getString(R.string.auto_catch_up), host.getString(R.string.auto_catch_up_desc), settings.autoCatchUp) {
                settings.autoCatchUp = it; settings.save(host); Engine.setAutoCatchUp(it)
            })
            addView(ui.pickerRow(host.getString(R.string.sensitivity), { sensLabel(settings.sensitivity) }) { done ->
                host.choose(host.getString(R.string.sensitivity), (0..2).map { sensLabel(it) }, settings.sensitivity) {
                    settings.sensitivity = it; settings.save(host); done()
                }
            })
            addView(ui.text(host.getString(R.string.sensitivity_desc), Ui.T.Caption), ui.lp(bottom = 8))
            addView(ui.text(host.getString(R.string.src_note), Ui.T.Caption), ui.lp(bottom = 4))
        })

        // ---------------------------------------------------------------- instructions
        addView(ui.section(host.getString(R.string.sec_text)))
        addView(ui.card {
            addView(ui.field(host.getString(R.string.extra_instruction), settings.instruction, lines = 2) {
                settings.instruction = it; settings.save(host)
            })
            addView(ui.space(12))
            addView(ui.field(host.getString(R.string.glossary), settings.glossary, lines = 4) {
                settings.glossary = it; settings.save(host)
            })
            addView(ui.text(host.getString(R.string.glossary_hint), Ui.T.Caption), ui.lp(top = 6, bottom = 4))
        })

        // ---------------------------------------------------------------- app
        addView(ui.section(host.getString(R.string.sec_app)))
        addView(ui.card {
            addView(ui.pickerRow(host.getString(R.string.ui_language), { uiLangLabel() }) { _ ->
                val tags = listOf("", "fa", "en")
                val names = listOf(host.getString(R.string.lang_system), "فارسی", "English")
                host.choose(host.getString(R.string.ui_language), names, tags.indexOfFirst { it.isNotEmpty() && AppCompatDelegate.getApplicationLocales().toLanguageTags().startsWith(it) }.coerceAtLeast(0)) {
                    AppCompatDelegate.setApplicationLocales(
                        if (tags[it].isEmpty()) LocaleListCompat.getEmptyLocaleList() else LocaleListCompat.forLanguageTags(tags[it])
                    )
                }
            })
        })
    }

    override fun refresh() {
        (langRow.tag as? () -> Unit)?.invoke()
        styleRow.visibility = if (settings.lang == "fa") View.VISIBLE else View.GONE
    }
}
