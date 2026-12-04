package ir.dubfarsi.live

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.view.Gravity
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.google.android.material.button.MaterialButton
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.snackbar.Snackbar
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import com.google.android.material.R as M

/**
 * Saved keys are shown as cards (masked, with a show/hide eye and a delete button that asks first and can be
 * undone); new keys are added through a dialog with a Paste button and validation. A key is never edited in place.
 */
class KeysPage(private val host: MainActivity) : Page {
    private val ui = host.ui
    private val settings get() = host.settings
    private val KEYS_URL = "https://aistudio.google.com/api-keys"
    private val MIN_LEN = 20

    private class Row(val key: String, val dot: GradientDrawable, val status: TextView)

    private val rows = ArrayList<Row>()
    private val revealed = HashSet<String>()
    private lateinit var list: LinearLayout
    private lateinit var summary: TextView
    private lateinit var testCard: View
    private lateinit var testText: TextView
    private var testing = false

    override val view: View = ui.col(16) {
        addView(ui.card(filled = true) {
            addView(ui.text(host.getString(R.string.sec_keys), Ui.T.Title))
            summary = ui.text("", Ui.T.Caption).apply { setPadding(0, ui.dp(2), 0, ui.dp(6)) }
            addView(summary)
            addView(ui.text(host.getString(R.string.keys_hint), Ui.T.Caption))
        })
        list = ui.col()
        addView(list, ui.lp(top = 12))
        addView(ui.row {
            addView(ui.button(host.getString(R.string.add_key), R.drawable.ic_add, Ui.B.Filled) { addDialog() })
            addView(ui.button(host.getString(R.string.test_all), R.drawable.ic_check, Ui.B.Outlined) { testAll() }, ui.lp(-2, start = 8))
            addView(ui.button(host.getString(R.string.get_key), R.drawable.ic_open, Ui.B.Text) {
                host.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(KEYS_URL)))
            }, ui.lp(-2, start = 4))
        }, ui.lp(top = 4))
        testCard = ui.card { testText = ui.text("", Ui.T.Body); addView(testText) }.apply { visibility = View.GONE }
        addView(testCard, ui.lp(top = 12))
        rebuild()
    }

    // ------------------------------------------------------------------ list
    private fun masked(k: String) = if (k.length > 12) k.take(4) + "••••••••" + k.takeLast(4) else "••••••••"

    /** Key text is always left-to-right, even in a right-to-left screen, so the dots and letters never get reordered. */
    private fun keyText(k: String) = ui.text(if (k in revealed) k else masked(k), Ui.T.Body).apply {
        typeface = Typeface.MONOSPACE
        textDirection = View.TEXT_DIRECTION_LTR
        textAlignment = View.TEXT_ALIGNMENT_VIEW_START
        textSize = 14f
        maxLines = 2
        letterSpacing = 0.02f
    }

    private fun rebuild() {
        list.removeAllViews()
        rows.clear()
        val keys = settings.keys
        if (keys.isEmpty()) {
            list.addView(ui.card {
                gravity = Gravity.CENTER_HORIZONTAL
                addView(ImageView(host).apply {
                    setImageResource(R.drawable.ic_key)
                    imageTintList = android.content.res.ColorStateList.valueOf(ui.primary)
                }, LinearLayout.LayoutParams(ui.dp(40), ui.dp(40)))
                addView(ui.text(host.getString(R.string.keys_empty_title), Ui.T.Heading).apply { textAlignment = View.TEXT_ALIGNMENT_CENTER }, ui.lp(top = 8))
                addView(ui.text(host.getString(R.string.keys_empty_desc), Ui.T.Caption).apply { textAlignment = View.TEXT_ALIGNMENT_CENTER }, ui.lp(top = 4, bottom = 6))
            })
        }
        for (k in keys) {
            val dotShape = GradientDrawable().apply { shape = GradientDrawable.OVAL }
            val status = ui.text("", Ui.T.Caption)
            val kt = keyText(k)
            val eye = ui.iconButton(if (k in revealed) R.drawable.ic_visibility_off else R.drawable.ic_visibility,
                host.getString(if (k in revealed) R.string.key_hide else R.string.key_show)) {
                if (!revealed.remove(k)) revealed.add(k)
                rebuild()
            }
            val del = ui.iconButton(R.drawable.ic_delete, host.getString(R.string.remove), ui.danger) { confirmRemove(k) }
            list.addView(ui.card {
                addView(ui.row {
                    addView(ImageView(host).apply {
                        setImageResource(R.drawable.ic_key)
                        imageTintList = android.content.res.ColorStateList.valueOf(ui.color(M.attr.colorOnPrimaryContainer))
                        setPadding(ui.dp(9), ui.dp(9), ui.dp(9), ui.dp(9))
                        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(ui.color(M.attr.colorPrimaryContainer)) }
                    }, LinearLayout.LayoutParams(ui.dp(40), ui.dp(40)).apply { marginEnd = ui.dp(12) })
                    addView(ui.col {
                        addView(kt)
                        addView(ui.row {
                            addView(View(host).apply { background = dotShape }, LinearLayout.LayoutParams(ui.dp(8), ui.dp(8)).apply { marginEnd = ui.dp(6) })
                            addView(status)
                        }, ui.lp(top = 4))
                    }, ui.lp(0, weight = 1f))
                    addView(eye)
                    addView(del)
                })
            }, ui.lp(bottom = 8))
            rows.add(Row(k, dotShape, status))
        }
        refresh()
    }

    // ------------------------------------------------------------------ add
    private fun addDialog() {
        val input = ui.field(host.getString(R.string.key_input_hint), "", lines = 3) {}
        input.isErrorEnabled = true
        val holder = ui.col(0) { setPadding(ui.dp(20), ui.dp(8), ui.dp(20), 0); addView(input) }
        val dialog = MaterialAlertDialogBuilder(host)
            .setTitle(R.string.add_key_title)
            .setView(holder)
            .setNeutralButton(R.string.key_paste, null)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.add_key_confirm, null)
            .create()
        dialog.setOnShowListener {
            input.editText?.requestFocus()
            dialog.getButton(android.app.AlertDialog.BUTTON_NEUTRAL).setOnClickListener {      // paste without closing
                val clip = (host.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).primaryClip
                val t = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(host)?.toString().orEmpty()
                if (t.isNotBlank()) { input.editText?.setText(t.trim()); input.error = null }
            }
            dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val found = KeyPool.parse(input.editText?.text?.toString())
                val short = found.firstOrNull { it.length < MIN_LEN }
                val fresh = found.filter { it !in settings.keys }
                when {
                    found.isEmpty() -> input.error = host.getString(R.string.key_err_empty)
                    short != null -> input.error = host.getString(R.string.key_err_short, KeyPool.mask(short))
                    fresh.isEmpty() -> input.error = host.getString(R.string.key_err_dup)
                    else -> {
                        settings.keys = settings.keys + fresh
                        settings.save(host)
                        rebuild()
                        dialog.dismiss()
                        snack(host.getString(R.string.key_added, fresh.size), null)
                    }
                }
            }
        }
        dialog.show()
    }

    // ------------------------------------------------------------------ remove (asks first, then offers undo)
    private fun confirmRemove(k: String) {
        MaterialAlertDialogBuilder(host)
            .setTitle(R.string.key_remove_title)
            .setMessage(host.getString(R.string.key_remove_msg, masked(k)))
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.remove) { _, _ ->
                val at = settings.keys.indexOf(k)
                settings.keys = settings.keys - k
                settings.save(host)
                revealed.remove(k)
                rebuild()
                snack(host.getString(R.string.key_removed), host.getString(R.string.key_undo)) {
                    if (k !in settings.keys) {
                        settings.keys = settings.keys.toMutableList().also { it.add(at.coerceIn(0, it.size), k) }
                        settings.save(host)
                        rebuild()
                    }
                }
            }
            .show()
    }

    private fun snack(msg: String, action: String?, onAction: (() -> Unit)? = null) {
        val s = Snackbar.make(host.findViewById(android.R.id.content), msg, Snackbar.LENGTH_LONG)
        if (action != null && onAction != null) s.setAction(action) { onAction() }
        s.show()
    }

    // ------------------------------------------------------------------ test
    private fun testAll() {
        val keys = settings.keys
        if (keys.isEmpty()) { Toast.makeText(host, R.string.need_key, Toast.LENGTH_SHORT).show(); return }
        if (testing) return
        testing = true
        testCard.visibility = View.VISIBLE
        testText.text = host.getString(R.string.testing)
        host.scope.launch {
            val res = keys.map { k -> async { k to Engine.testKey(k) } }.awaitAll()
            val good = res.count { it.second.first == null }
            testText.text = (listOf(host.getString(R.string.test_result, good, keys.size)) + res.map { (k, r) ->
                if (r.first == null) host.getString(R.string.test_line_ok, KeyPool.mask(k), r.second)
                else host.getString(R.string.test_line_fail, KeyPool.mask(k), r.first!!.take(120))
            }).joinToString("\n")
            testing = false
        }
    }

    override fun refresh() {
        // the list can change from another screen's flow (never here without rebuild), so only statuses move
        if (rows.map { it.key } != settings.keys) { rebuild(); return }
        val hm = SimpleDateFormat("HH:mm", Locale.getDefault())
        var ready = 0
        for (r in rows) {
            val s = KeyPool.status(r.key)
            val until = hm.format(Date(s.untilMs))
            r.status.text = when (s.state) {
                "active" -> host.getString(R.string.key_active)
                "burst" -> host.getString(R.string.key_burst, until)
                "daily" -> host.getString(R.string.key_daily, until)
                "bad" -> host.getString(R.string.key_bad)
                else -> host.getString(R.string.key_ready)
            }
            val c = when (s.state) { "bad" -> ui.danger; "burst", "daily" -> ui.warn; else -> ui.ok }
            r.dot.setColor(c)
            r.status.setTextColor(c)
            if (s.state == "active" || s.state == "ready") ready++
        }
        summary.text = host.getString(R.string.keys_summary, rows.size, ready)
    }
}
