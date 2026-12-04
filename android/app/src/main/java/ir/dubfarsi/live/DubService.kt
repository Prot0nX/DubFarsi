package ir.dubfarsi.live

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.widget.Toast
import androidx.core.app.NotificationCompat

/** Foreground service that keeps the dubbing pipeline (and the MediaProjection grant) alive. */
class DubService : Service() {
    companion object {
        const val ACTION_START = "ir.dubfarsi.live.START"
        const val ACTION_STOP = "ir.dubfarsi.live.STOP"
        const val EXTRA_CODE = "code"
        const val EXTRA_DATA = "data"
        private const val CHANNEL = "dub"
        private const val NOTIF_ID = 1
    }

    private var wake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                Engine.stop()
                if (Engine.status == Engine.Status.IDLE) finish()
            }
            ACTION_START -> start(intent)
            else -> stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun start(intent: Intent) {
        val settings = Settings.load(this)
        val mic = settings.source == "mic"
        createChannel()
        val type = if (mic) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
        else ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIF_ID, notification(), type)
            else startForeground(NOTIF_ID, notification())
        } catch (e: Exception) {       // e.g. started in the background without the needed permission
            Toast.makeText(this, e.message ?: "foreground service", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        var proj: MediaProjection? = null
        if (!mic) {
            val data: Intent? = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(EXTRA_DATA, Intent::class.java)
            else @Suppress("DEPRECATION") intent.getParcelableExtra(EXTRA_DATA)
            val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            proj = data?.let { mpm.getMediaProjection(intent.getIntExtra(EXTRA_CODE, 0), it) }
            if (proj == null) {
                Toast.makeText(this, R.string.capture_denied, Toast.LENGTH_LONG).show()
                finish()
                return
            }
            proj.registerCallback(object : MediaProjection.Callback() {   // required on Android 14+
                override fun onStop() { Engine.stop() }
            }, null)
        }

        Engine.appCtx = applicationContext
        Engine.onFinished = { finish() }
        wake = (getSystemService(Context.POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "dub:live").apply { acquire(6 * 60 * 60 * 1000L) }
        if (!Engine.start(this, settings, proj)) {
            Toast.makeText(this, R.string.log_no_capture, Toast.LENGTH_LONG).show()
            finish()
        }
    }

    private fun finish() {
        Engine.onFinished = null
        wake?.let { if (it.isHeld) it.release() }
        wake = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        Engine.onFinished = null
        Engine.stop()
        wake?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }

    private fun createChannel() {
        val nm = getSystemService(NotificationManager::class.java)
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, getString(R.string.notif_channel), NotificationManager.IMPORTANCE_LOW)
            )
        }
    }

    private fun notification(): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, DubService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(getString(R.string.notif_title))
            .setContentText(getString(R.string.notif_text))
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(0, getString(R.string.notif_stop), stop)
            .build()
    }
}
