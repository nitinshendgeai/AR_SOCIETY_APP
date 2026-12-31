package `in`.duxos.society

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import io.flutter.embedding.android.FlutterFragmentActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

// FlutterFragmentActivity, not FlutterActivity — the local_auth plugin's
// biometric prompt (androidx.biometric.BiometricPrompt) requires a
// FragmentActivity host and throws at runtime otherwise.
class MainActivity: FlutterFragmentActivity() {
    private var tone: Ringtone? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        createVisitorChannel()
    }

    // While the app is open Android shows no notification for a push, so the app sounds it itself: Dart asks
    // for the same tone the channel uses ("play") and stops it when the alert is answered ("stop").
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

    // The phone's own notification tone, played as a notification: at the volume the person set for notifications
    // (silent and vibrate are respected), not forced louder and not a ringtone. It is whatever tone they chose in
    // the phone's settings.
    private fun playRing() {
        stopRing()
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION) ?: return
        tone = RingtoneManager.getRingtone(applicationContext, uri)?.apply {
            audioAttributes = notificationAudio()
            play()
        }
    }

    private fun stopRing() {
        tone?.stop()
        tone = null
    }

    private fun notificationAudio(): AudioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_NOTIFICATION)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()

    override fun onDestroy() {
        stopRing()
        super.onDestroy()
    }

    // The channel an urgent push (a visitor at the gate) is sent to: the server names it in the message
    // (URGENT_CHANNEL_ID in push_service.py) and Android takes the sound, importance and vibration from the
    // channel, not from the message, so it has to exist before the push arrives. It uses the phone's default
    // notification tone (following the phone's setting if the person changes it), heads-up, with the phone's
    // standard vibration. Once a channel is created Android keeps the user's own settings for it, so changing
    // the sound later needs a new channel id: this is "_v2", and the first one, which had a bundled ring sound,
    // is removed.
    private fun createVisitorChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.deleteNotificationChannel("visitor_alerts")
        val channel = NotificationChannel(
            "visitor_alerts_v2", "Visitor at the gate", NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Sounds when a visitor is waiting at the gate for your approval"
            setSound(Settings.System.DEFAULT_NOTIFICATION_URI, notificationAudio())
            enableVibration(true)
            enableLights(true)
            lockscreenVisibility = android.app.Notification.VISIBILITY_PUBLIC
        }
        manager.createNotificationChannel(channel)
    }
}
