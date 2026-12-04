package ir.dubfarsi.live

import android.animation.ValueAnimator
import android.content.Intent
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.text.SpannableStringBuilder
import android.text.style.AbsoluteSizeSpan
import android.text.style.ForegroundColorSpan
import android.text.style.StyleSpan
import android.view.Gravity
import android.view.View
import android.view.animation.LinearInterpolator
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.google.android.material.button.MaterialButton
import com.google.android.material.button.MaterialButtonToggleGroup
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.google.android.material.slider.Slider
import com.google.android.material.R as M

interface Page {
    val view: View
    fun refresh() {}
}

/** The main screen: one big start/stop button, live numbers and meters, quick controls and captions. */
class DubPage(private val host: MainActivity) : Page {
    private val ui = host.ui
    private val settings get() = host.settings

    private lateinit var dot: View
    private lateinit var statusText: TextView
    private lateinit var tapHint: TextView
    private lateinit var ring: View
    private lateinit var mainBtn: MaterialButton
    private lateinit var chips: ChipGroup
    private lateinit var inMeter: LinearProgressIndicator
    private lateinit var outMeter: LinearProgressIndicator
    private lateinit var langRow: View
    private lateinit var sourceGroup: MaterialButtonToggleGroup
    private lateinit var muteBtn: MaterialButton
    private lateinit var volLabel: TextView
    private lateinit var volSlider: Slider
    private lateinit var catchBtn: MaterialButton
    private lateinit var captions: TextView
    private var shownVersion = -1
    private var pulse: ValueAnimator? = null
    private var lastStatus: Engine.Status? = null
    private var lastMuted: Boolean? = null
    private lateinit var chipLag: Chip
    private lateinit var chipQueue: Chip
    private lateinit var chipSpeed: Chip
    private lateinit var chipKey: Chip
    private lateinit var chipUsage: Chip

    private val dotShape = GradientDrawable().apply { shape = GradientDrawable.OVAL }

    override val view: View = ui.col(16) {
        // ---------------------------------------------------------------- hero
        addView(ui.card(filled = true) {
            gravity = Gravity.CENTER_HORIZONTAL
            addView(ui.row {
                gravity = Gravity.CENTER
                dot = View(host).apply { background = dotShape }
                addView(dot, LinearLayout.LayoutParams(ui.dp(10), ui.dp(10)).apply { marginEnd = ui.dp(8) })
                statusText = ui.text("", Ui.T.Title)
                addView(statusText)
            })
            tapHint = ui.text("", Ui.T.Caption).apply { gravity = Gravity.CENTER; textAlignment = View.TEXT_ALIGNMENT_CENTER }
            addView(tapHint, ui.lp(top = 2))

            val frame = FrameLayout(host)
            ring = View(host).apply { setBackgroundResource(R.drawable.pulse_ring); alpha = 0f }
            frame.addView(ring, FrameLayout.LayoutParams(ui.dp(112), ui.dp(112), Gravity.CENTER))
            mainBtn = MaterialButton(host).apply {
                cornerRadius = ui.dp(60)
                insetTop = 0; insetBottom = 0
                setPadding(0, 0, 0, 0)
                iconPadding = 0
                iconSize = ui.dp(48)
                iconGravity = MaterialButton.ICON_GRAVITY_TEXT_START
                setIconResource(R.drawable.ic_play)
                elevation = ui.dpf(4)
                setOnClickListener { host.toggle() }
            }
            frame.addView(mainBtn, FrameLayout.LayoutParams(ui.dp(112), ui.dp(112), Gravity.CENTER))
            addView(frame, ui.lp(ui.dp(200), ui.dp(170), top = 8, bottom = 4).apply { gravity = Gravity.CENTER_HORIZONTAL })

            chips = ChipGroup(host).apply { isSingleLine = false; chipSpacingVertical = 0 }
            chipLag = chip(); chipQueue = chip(); chipSpeed = chip(); chipKey = chip(); chipUsage = chip()
            for (c in listOf(chipLag, chipQueue, chipSpeed, chipKey, chipUsage)) { c.visibility = View.GONE; chips.addView(c) }
            val chipsHolder = LinearLayout(host).apply { gravity = Gravity.CENTER_HORIZONTAL; addView(chips) }
            addView(chipsHolder, ui.lp(top = 4))

            inMeter = meter()
            outMeter = meter()
            addView(meterRow(ui.text(host.getString(R.string.meter_in), Ui.T.Caption), inMeter), ui.lp(top = 12))
            addView(meterRow(ui.text(host.getString(R.string.meter_out), Ui.T.Caption), outMeter), ui.lp(top = 6))
        })

        // ---------------------------------------------------------------- quick controls
        addView(ui.section(host.getString(R.string.sec_quick)))
        addView(ui.card {
            langRow = ui.pickerRow(host.getString(R.string.target_lang), { Settings.LANGS[settings.lang] ?: settings.lang }) { done ->
                host.chooseLanguage { done() }
            }
            addView(langRow)

            addView(ui.text(host.getString(R.string.source), Ui.T.Caption), ui.lp(top = 8, bottom = 6))
            sourceGroup = MaterialButtonToggleGroup(host).apply {
                isSingleSelection = true
                isSelectionRequired = true
                fun seg(id: Int, label: String, icon: Int) = MaterialButton(host, null, M.attr.materialButtonOutlinedStyle).apply {
                    this.id = id; text = label; isAllCaps = false; setIconResource(icon); iconPadding = ui.dp(6)
                }
                addView(seg(1, host.getString(R.string.src_system_short), R.drawable.ic_speaker), LinearLayout.LayoutParams(0, -2, 1f))
                addView(seg(2, host.getString(R.string.src_mic_short), R.drawable.ic_mic), LinearLayout.LayoutParams(0, -2, 1f))
                check(if (settings.source == "mic") 2 else 1)
                addOnButtonCheckedListener { _, id, checked ->
                    if (checked) { settings.source = if (id == 2) "mic" else "system"; settings.save(host) }
                }
            }
            addView(sourceGroup, ui.lp())

            addView(ui.text(host.getString(R.string.dub_volume), Ui.T.Caption), ui.lp(top = 14))
            addView(ui.row {
                muteBtn = ui.iconButton(R.drawable.ic_volume_up, host.getString(R.string.mute)) {
                    Engine.setMuted(!Engine.muted)
                    refresh()
                }
                addView(muteBtn)
                volSlider = ui.slider(0f, 200f, snap(settings.dubVolume), 5f) { v, fromUser ->
                    if (fromUser) { settings.dubVolume = v.toInt(); Engine.setVolume(v.toInt()); volLabel.text = "${v.toInt()}%" }
                }
                volSlider.addOnSliderTouchListener(object : Slider.OnSliderTouchListener {
                    override fun onStartTrackingTouch(slider: Slider) {}
                    override fun onStopTrackingTouch(slider: Slider) { settings.save(host) }
                })
                addView(volSlider, ui.lp(0, weight = 1f))
                volLabel = ui.text("${settings.dubVolume}%", Ui.T.Caption).apply { minWidth = ui.dp(40); gravity = Gravity.END }
                addView(volLabel)
            })

            addView(ui.switchRow(host.getString(R.string.duck), host.getString(R.string.duck_desc), settings.duck) {
                settings.duck = it; settings.save(host); Engine.setDuck(it)
            }, ui.lp(top = 6))
            addView(ui.switchRow(host.getString(R.string.boost), host.getString(R.string.boost_desc), settings.boost) {
                settings.boost = it; settings.save(host); Engine.setBoost(it)
            })

            catchBtn = ui.button(host.getString(R.string.catch_up), R.drawable.ic_fast_forward, Ui.B.Tonal) {
                Engine.catchUp()
                Toast.makeText(host, R.string.catch_up_done, Toast.LENGTH_SHORT).show()
            }
            addView(catchBtn, ui.lp(top = 6, bottom = 4))
        })

        // ---------------------------------------------------------------- captions
        addView(ui.section(host.getString(R.string.captions)))
        addView(ui.card {
            addView(ui.row {
                addView(ui.text("", Ui.T.Caption), ui.lp(0, weight = 1f))
                addView(ui.iconButton(R.drawable.ic_share, host.getString(R.string.share)) { share() })
                addView(ui.iconButton(R.drawable.ic_clear, host.getString(R.string.clear)) { Engine.clearTranscript() })
            })
            captions = ui.text("", Ui.T.Body).apply { setTextIsSelectable(true); setLineSpacing(0f, 1.15f) }
            addView(captions, ui.lp(top = 2, bottom = 4))
        })
    }

    /** the volume slider moves in steps of 5 */
    private fun snap(v: Int) = (Math.round(v / 5f) * 5).coerceIn(0, 200).toFloat()

    private fun meter() = LinearProgressIndicator(host).apply {
        max = 100
        trackCornerRadius = ui.dp(4)
        trackThickness = ui.dp(6)
        isIndeterminate = false
        setIndicatorColor(ui.primary)
        trackColor = ui.color(M.attr.colorSurfaceContainer)
    }

    private fun meterRow(label: TextView, bar: LinearProgressIndicator) = ui.row {
        label.minWidth = ui.dp(64)
        addView(label)
        addView(bar, ui.lp(0, weight = 1f))
    }

    private fun share() {
        val t = Engine.transcriptText()
        if (t.isNotEmpty()) host.startActivity(
            Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, t), null)
        )
    }

    private fun chip() = Chip(host).apply {
        isClickable = false
        isCheckable = false
        isFocusable = false
        textSize = 12.5f
        chipMinHeight = ui.dpf(30)
        setChipBackgroundColor(android.content.res.ColorStateList.valueOf(ui.color(M.attr.colorSurfaceContainerLow)))
        chipStrokeWidth = ui.dpf(1)
    }

    private fun show(c: Chip, on: Boolean, text: String = "", tint: Int? = null) {
        c.visibility = if (on) View.VISIBLE else View.GONE
        if (!on) return
        c.text = text
        c.setChipStrokeColor(android.content.res.ColorStateList.valueOf(tint ?: ui.outline))
        c.setTextColor(tint ?: ui.onSurface)
    }

    private fun setPulse(on: Boolean) {
        if (on == (pulse != null)) return
        pulse?.cancel()
        pulse = null
        if (!on) { ring.alpha = 0f; ring.scaleX = 1f; ring.scaleY = 1f; return }
        pulse = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 1700
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener {
                val t = it.animatedValue as Float
                ring.scaleX = 1f + 0.5f * t
                ring.scaleY = 1f + 0.5f * t
                ring.alpha = 0.30f * (1f - t)
            }
            start()
        }
    }

    override fun refresh() {
        val st = Engine.status
        val live = st == Engine.Status.LIVE
        val busy = st != Engine.Status.IDLE
        // ---- status + button
        val (label, color) = when (st) {
            Engine.Status.IDLE -> R.string.status_idle to ui.onSurfaceVariant
            Engine.Status.STARTING -> R.string.status_starting to ui.warn
            Engine.Status.LIVE -> R.string.status_live to ui.ok
            Engine.Status.STOPPING -> R.string.status_stopping to ui.warn
        }
        dotShape.setColor(color)
        statusText.text = host.getString(label)
        tapHint.text = host.getString(if (busy) R.string.tap_stop else R.string.tap_start)
        mainBtn.contentDescription = tapHint.text
        if (st != lastStatus) {
            lastStatus = st
            mainBtn.setIconResource(if (busy) R.drawable.ic_stop else R.drawable.ic_play)
            mainBtn.backgroundTintList = android.content.res.ColorStateList.valueOf(if (busy) ui.danger else ui.primary)
            mainBtn.iconTint = android.content.res.ColorStateList.valueOf(android.graphics.Color.WHITE)
            setPulse(live)
        }
        mainBtn.isEnabled = st != Engine.Status.STOPPING

        // ---- numbers
        val lag = Engine.lagSec
        val q = Engine.queuedSecs
        val keys = settings.keys
        val ck = Engine.currentKey
        show(chipLag, busy && lag != null, if (lag != null) host.getString(R.string.stat_lag, lag) else "")
        show(chipQueue, busy, host.getString(R.string.stat_queue, q), if (q > 2.0) ui.warn else null)
        show(chipSpeed, busy && Engine.playSpeed > 1.01f, host.getString(R.string.stat_speed, Engine.playSpeed), ui.warn)
        show(chipKey, busy && keys.size > 1 && ck != null && ck in keys,
            if (ck != null && ck in keys) host.getString(R.string.key_n, keys.indexOf(ck) + 1, keys.size) else "")
        show(chipUsage, busy, host.getString(R.string.stat_usage, Engine.sentSecs / 60 + Engine.recvSecs / 60))
        inMeter.setProgressCompat((Engine.inLevel * 100).toInt(), true)
        outMeter.setProgressCompat((Engine.outLevel * 100).toInt(), true)

        // ---- controls
        sourceGroup.isEnabled = !busy
        for (i in 0 until sourceGroup.childCount) sourceGroup.getChildAt(i).isEnabled = !busy
        catchBtn.isEnabled = live
        val muted = Engine.muted
        if (muted != lastMuted) {
            lastMuted = muted
            muteBtn.setIconResource(if (muted) R.drawable.ic_volume_off else R.drawable.ic_volume_up)
            muteBtn.contentDescription = host.getString(if (muted) R.string.unmute else R.string.mute)
        }
        (langRow.tag as? () -> Unit)?.invoke()
        val want = if (settings.source == "mic") 2 else 1
        if (sourceGroup.checkedButtonId != want) sourceGroup.check(want)
        if (volSlider.value != snap(settings.dubVolume) && !volSlider.isPressed) volSlider.value = snap(settings.dubVolume)
        volLabel.text = "${settings.dubVolume}%"

        // ---- captions: the last few turns, the dub bold and the source quiet
        if (Engine.version != shownVersion) {
            shownVersion = Engine.version
            val b = SpannableStringBuilder()
            for ((src, dst) in Engine.snapshot().takeLast(8)) {
                if (src.isBlank() && dst.isBlank()) continue
                if (dst.isNotBlank()) {
                    val s0 = b.length
                    b.append(dst.trim()).append('\n')
                    b.setSpan(StyleSpan(Typeface.BOLD), s0, b.length, 0)
                    b.setSpan(AbsoluteSizeSpan(17, true), s0, b.length, 0)
                }
                if (src.isNotBlank()) {
                    val s0 = b.length
                    b.append(src.trim()).append('\n')
                    b.setSpan(ForegroundColorSpan(ui.onSurfaceVariant), s0, b.length, 0)
                    b.setSpan(AbsoluteSizeSpan(13, true), s0, b.length, 0)
                }
                b.append('\n')
            }
            if (b.isEmpty()) {
                captions.text = host.getString(R.string.captions_empty)
                captions.setTextColor(ui.onSurfaceVariant)
            } else {
                captions.text = b.trimEnd()
                captions.setTextColor(ui.onSurface)
            }
        }
    }
}
