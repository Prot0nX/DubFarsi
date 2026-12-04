package ir.dubfarsi.live

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel

/** Three screens (Dub, Keys, Settings) behind a bottom bar; all views are built in code. */
class MainActivity : AppCompatActivity() {
    private val REQ_PERM = 10
    private val REQ_CAPTURE = 11

    lateinit var ui: Ui
        private set
    lateinit var settings: Settings
        private set
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val handler = Handler(Looper.getMainLooper())

    private lateinit var pages: List<Page>
    private lateinit var holders: List<View>
    private var current = 0
    private lateinit var navView: BottomNavigationView

    private val tick = object : Runnable {
        override fun run() {
            pages[current].refresh()
            handler.postDelayed(this, 250)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ui = Ui(this)
        KeyPool.init(this)
        Engine.appCtx = applicationContext
        settings = Settings.load(this)

        pages = listOf(DubPage(this), KeysPage(this), SettingsPage(this))
        holders = pages.map { p ->
            ScrollView(this).apply {
                isFillViewport = true
                clipToPadding = false
                addView(p.view, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
                visibility = View.GONE
            }
        }
        val content = FrameLayout(this).apply { holders.forEach { addView(it) } }

        navView = BottomNavigationView(this).apply {
            labelVisibilityMode = BottomNavigationView.LABEL_VISIBILITY_LABELED
            val items = listOf(
                R.string.nav_dub to R.drawable.ic_translate,
                R.string.nav_keys to R.drawable.ic_key,
                R.string.nav_settings to R.drawable.ic_settings,
            )
            items.forEachIndexed { i, (label, icon) -> menu.add(0, i, i, getString(label)).setIcon(icon) }
            setOnItemSelectedListener { show(it.itemId); true }
        }
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(content, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
            addView(navView, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        })
        current = savedInstanceState?.getInt("page") ?: 0
        navView.selectedItemId = current
        show(current)
    }

    private fun show(i: Int) {
        current = i
        holders.forEachIndexed { n, h -> h.visibility = if (n == i) View.VISIBLE else View.GONE }
        pages[i].refresh()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt("page", current)
    }

    // ------------------------------------------------------------------ pickers shared by the screens
    fun choose(title: String, items: List<String>, selected: Int, onPick: (Int) -> Unit) {
        MaterialAlertDialogBuilder(this)
            .setTitle(title)
            .setSingleChoiceItems(items.toTypedArray(), selected) { d, which -> onPick(which); d.dismiss() }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    fun chooseLanguage(done: () -> Unit) {
        val codes = Settings.LANGS.keys.toList()
        choose(getString(R.string.target_lang), Settings.LANGS.values.toList(), codes.indexOf(settings.lang).coerceAtLeast(0)) {
            settings.lang = codes[it]
            settings.save(this)
            done()
        }
    }

    // ------------------------------------------------------------------ start / stop
    fun toggle() {
        if (Engine.status != Engine.Status.IDLE) {
            startService(Intent(this, DubService::class.java).setAction(DubService.ACTION_STOP))
            return
        }
        if (settings.keys.isEmpty()) {
            Toast.makeText(this, R.string.need_key, Toast.LENGTH_LONG).show()
            nav(1)
            return
        }
        settings.save(this)
        val need = ArrayList<String>()
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
            need.add(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            need.add(Manifest.permission.POST_NOTIFICATIONS)
        if (need.isNotEmpty()) ActivityCompat.requestPermissions(this, need.toTypedArray(), REQ_PERM) else begin()
    }

    private fun nav(i: Int) { navView.selectedItemId = i }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_PERM) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) begin()
        else Toast.makeText(this, R.string.perm_audio, Toast.LENGTH_LONG).show()
    }

    private fun begin() {
        if (settings.source == "mic") {
            ContextCompat.startForegroundService(this, Intent(this, DubService::class.java).setAction(DubService.ACTION_START))
        } else {
            val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            @Suppress("DEPRECATION")
            startActivityForResult(mpm.createScreenCaptureIntent(), REQ_CAPTURE)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_CAPTURE) return
        if (resultCode == RESULT_OK && data != null) {
            ContextCompat.startForegroundService(
                this, Intent(this, DubService::class.java).setAction(DubService.ACTION_START)
                    .putExtra(DubService.EXTRA_CODE, resultCode).putExtra(DubService.EXTRA_DATA, data)
            )
        } else Toast.makeText(this, R.string.capture_denied, Toast.LENGTH_LONG).show()
    }

    override fun onResume() {
        super.onResume()
        handler.post(tick)
    }

    override fun onPause() {
        handler.removeCallbacks(tick)
        settings.save(this)
        super.onPause()
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}
