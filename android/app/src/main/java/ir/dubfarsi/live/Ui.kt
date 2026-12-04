package ir.dubfarsi.live

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.annotation.AttrRes
import androidx.annotation.DrawableRes
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.color.MaterialColors
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.slider.Slider
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.google.android.material.R as M

/** Small view factory so the screens read like a description of the layout (no layout XML). */
class Ui(val ctx: Context) {
    fun dp(v: Int) = (v * ctx.resources.displayMetrics.density).toInt()
    fun dpf(v: Int) = v * ctx.resources.displayMetrics.density

    fun color(@AttrRes attr: Int): Int = MaterialColors.getColor(ctx, attr, Color.MAGENTA)
    val onSurface get() = color(M.attr.colorOnSurface)
    val onSurfaceVariant get() = color(M.attr.colorOnSurfaceVariant)
    val primary get() = color(M.attr.colorPrimary)
    val outline get() = color(M.attr.colorOutlineVariant)
    val ok get() = color(R.attr.colorOk)
    val warn get() = color(R.attr.colorWarn)
    val danger get() = color(R.attr.colorDanger)

    enum class T(val size: Float, val bold: Boolean) { Display(26f, true), Title(18f, true), Heading(16f, true), Body(14.5f, false), Caption(12.5f, false) }

    fun text(s: CharSequence = "", t: T = T.Body, color: Int = if (t == T.Caption) onSurfaceVariant else onSurface) = TextView(ctx).apply {
        text = s
        textSize = t.size
        setTextColor(color)
        if (t.bold) setTypeface(typeface, Typeface.BOLD)
        textAlignment = View.TEXT_ALIGNMENT_VIEW_START
    }

    fun col(pad: Int = 0, block: LinearLayout.() -> Unit = {}) = LinearLayout(ctx).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(pad), dp(pad), dp(pad), dp(pad))
        block()
    }

    fun row(center: Boolean = true, block: LinearLayout.() -> Unit = {}) = LinearLayout(ctx).apply {
        orientation = LinearLayout.HORIZONTAL
        if (center) gravity = Gravity.CENTER_VERTICAL
        block()
    }

    fun lp(w: Int = ViewGroup.LayoutParams.MATCH_PARENT, h: Int = ViewGroup.LayoutParams.WRAP_CONTENT, weight: Float = 0f,
           top: Int = 0, bottom: Int = 0, start: Int = 0, end: Int = 0) =
        LinearLayout.LayoutParams(w, h, weight).apply {
            topMargin = dp(top); bottomMargin = dp(bottom); marginStart = dp(start); marginEnd = dp(end)
        }

    fun space(h: Int) = View(ctx).apply { layoutParams = LinearLayout.LayoutParams(1, dp(h)) }

    /** A rounded surface with a hairline outline; children go into [content]. */
    fun card(filled: Boolean = false, content: LinearLayout.() -> Unit): MaterialCardView = MaterialCardView(ctx).apply {
        radius = dpf(22)
        cardElevation = 0f
        setCardBackgroundColor(if (filled) color(M.attr.colorSurfaceContainerHigh) else color(M.attr.colorSurfaceContainerLow))
        strokeWidth = if (filled) 0 else dp(1)
        strokeColor = outline
        addView(col(16) { content() })
    }

    fun section(title: String) = text(title, T.Caption, primary).apply {
        setTypeface(typeface, Typeface.BOLD)
        setPadding(dp(6), dp(18), dp(6), dp(6))
    }

    enum class B { Filled, Tonal, Outlined, Text }

    fun button(label: String, icon: Int = 0, style: B = B.Tonal, onClick: () -> Unit): MaterialButton {
        val attr = when (style) {
            B.Outlined -> M.attr.materialButtonOutlinedStyle
            B.Text -> M.attr.borderlessButtonStyle
            else -> M.attr.materialButtonStyle
        }
        return MaterialButton(ctx, null, attr).apply {
            text = label
            isAllCaps = false
            textSize = 14f
            cornerRadius = dp(14)
            if (icon != 0) { setIconResource(icon); iconGravity = MaterialButton.ICON_GRAVITY_TEXT_START; iconPadding = dp(8) }
            if (style == B.Tonal) {
                backgroundTintList = ColorStateList.valueOf(color(M.attr.colorSecondaryContainer))
                setTextColor(color(M.attr.colorOnSecondaryContainer))
                iconTint = ColorStateList.valueOf(color(M.attr.colorOnSecondaryContainer))
            }
            setOnClickListener { onClick() }
        }
    }

    fun iconButton(@DrawableRes icon: Int, desc: String, tint: Int = onSurfaceVariant, onClick: () -> Unit): MaterialButton =
        MaterialButton(ctx, null, M.attr.materialIconButtonStyle).apply {
            setIconResource(icon)
            iconTint = ColorStateList.valueOf(tint)
            contentDescription = desc
            setOnClickListener { onClick() }
        }

    /** Title + description on the left, a switch on the right. */
    fun switchRow(title: String, desc: String?, checked: Boolean, onChange: (Boolean) -> Unit): View {
        val sw = MaterialSwitch(ctx).apply { isChecked = checked; setOnCheckedChangeListener { _, v -> onChange(v) } }
        return row {
            setPadding(0, dp(8), 0, dp(8))
            addView(col { addView(text(title)); if (desc != null) addView(text(desc, T.Caption)) }, lp(0, weight = 1f, end = 12))
            addView(sw)
            setOnClickListener { sw.toggle() }
        }
    }

    /** A tappable row: label above, the current value below, a chevron-like arrow at the end. */
    fun pickerRow(title: String, value: () -> String, onClick: (refresh: () -> Unit) -> Unit): View {
        val v = text(value(), T.Body, primary)
        val r = row {
            setPadding(0, dp(10), 0, dp(10))
            addView(col { addView(text(title, T.Caption)); addView(v) }, lp(0, weight = 1f))
            addView(text("›", T.Title, onSurfaceVariant))
            isClickable = true
            isFocusable = true
        }
        r.setOnClickListener { onClick { v.text = value() } }
        r.tag = { v.text = value() }
        return r
    }

    fun field(hint: String, initial: String, lines: Int = 1, password: Boolean = false, onChange: (String) -> Unit): TextInputLayout {
        val til = TextInputLayout(ctx, null, M.attr.textInputOutlinedStyle).apply {
            this.hint = hint
            boxCornerRadiiInDp(14)
            if (password) endIconMode = TextInputLayout.END_ICON_PASSWORD_TOGGLE
        }
        val et = TextInputEditText(til.context).apply {
            setText(initial)
            textSize = 14.5f
            textAlignment = View.TEXT_ALIGNMENT_VIEW_START
            // single-line first: setSingleLine() installs a transformation method that would drop the password mask
            if (lines > 1) { minLines = lines; gravity = Gravity.TOP } else setSingleLine()
            inputType = when {
                password -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                lines > 1 -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
                else -> InputType.TYPE_CLASS_TEXT
            }
            addTextChangedListener(object : TextWatcher {
                override fun afterTextChanged(s: Editable?) = onChange(s.toString())
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            })
        }
        til.addView(et)
        return til
    }

    private fun TextInputLayout.boxCornerRadiiInDp(r: Int) = setBoxCornerRadii(dpf(r), dpf(r), dpf(r), dpf(r))

    fun slider(from: Float, to: Float, value: Float, step: Float = 0f, onChange: (Float, Boolean) -> Unit) = Slider(ctx).apply {
        valueFrom = from
        valueTo = to
        this.value = value
        if (step > 0f) stepSize = step
        addOnChangeListener { _, v, fromUser -> onChange(v, fromUser) }
    }
}
