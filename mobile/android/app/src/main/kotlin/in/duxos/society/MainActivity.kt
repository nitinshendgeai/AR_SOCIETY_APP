package `in`.duxos.society

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import io.flutter.embedding.android.FlutterFragmentActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

// FlutterFragmentActivity, not FlutterActivity — the local_auth plugin's
// biometric prompt (androidx.biometric.BiometricPrompt) requires a
// FragmentActivity host and throws at runtime otherwise.
class MainActivity: FlutterFragmentActivity() {
    private var ring: Ringtone? = null
    private val handler = Handler(Looper.getMainLooper())
    private val stopAfterAWhile = Runnable { stopRing() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        createVisitorChannel()
    }

    // While the app is open Android shows no notification for a push, so the app sounds it itself: Dart asks
    // for the same ringtone the channel uses ("play") and stops it when the alert is answered ("stop").
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "ar_society/visitor_ring")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "play" -> { playRing(); result.success(null) }
                    "stop" -> { stopRing(); result.success(null) }
                    else -> result.notImplemented()
                }
            }
        // Privacy policy and account deletion pages, opened in the phone's browser. Web addresses only.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "ar_society/links")
            .setMethodCallHandler { call, result ->
                val url = call.arguments as? String
                if (call.method != "open" || url == null || !url.startsWith("https://")) {
                    result.success(false)
                } else {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                        result.success(true)
                    } catch (e: ActivityNotFoundException) {
                        result.success(false)
                    }
                }
            }
    }

    // The phone's own ringtone, played as an incoming ring: whatever tune the person chose for calls, at the ring
    // volume, and a silent or vibrate phone stays quiet. It repeats until the alert is answered, for half a minute
    // at most. A call while it is still ringing changes nothing.
    private fun playRing() {
        if (ring?.isPlaying == true) return
        stopRing()
        val audio = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        if (audio.ringerMode != AudioManager.RINGER_MODE_NORMAL) return
        ring = RingtoneManager.getRingtone(applicationContext, Settings.System.DEFAULT_RINGTONE_URI)?.apply {
            audioAttributes = ringAudio()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isLooping = true
            play()
        }
        handler.postDelayed(stopAfterAWhile, 30_000)
    }

    private fun stopRing() {
        handler.removeCallbacks(stopAfterAWhile)
        ring?.stop()
        ring = null
    }

    private fun ringAudio(): AudioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()

    override fun onDestroy() {
        stopRing()
        super.onDestroy()
    }

    // The channel an urgent push (a visitor at the gate) is sent to: the server names it in the message
    // (RING_CHANNEL_ID in push_service.py) and Android takes the sound, importance and vibration from the
    // channel, not from the message, so it has to exist before the push arrives. It rings the phone's own ringtone
    // at the ring volume, heads-up, with a long vibration. Once a channel is created Android keeps the user's own
    // settings for it, so changing the sound later needs a new channel id: this is "_v4", and the earlier ones
    // are removed.
    private fun createVisitorChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.deleteNotificationChannel("visitor_alerts")
        manager.deleteNotificationChannel("visitor_alerts_v2")
        manager.deleteNotificationChannel("visitor_alerts_v3")
        val channel = NotificationChannel(
            "visitor_alerts_v4", "Visitor at the gate", NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Rings with your ringtone when a visitor is waiting at the gate for your approval"
            setSound(Settings.System.DEFAULT_RINGTONE_URI, ringAudio())
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 800, 400, 800, 400, 800, 400, 800)
            enableLights(true)
            lockscreenVisibility = android.app.Notification.VISIBILITY_PUBLIC
        }
        manager.createNotificationChannel(channel)
    }
}
