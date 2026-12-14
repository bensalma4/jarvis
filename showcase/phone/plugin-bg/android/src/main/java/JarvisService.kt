package com.bensalma4.jarvis.bg

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.google.android.gms.location.LocationCallback
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationResult
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import org.json.JSONObject
import java.io.File

/**
 * "JARVIS is active": keeps the app's process alive (so the sync server answers the laptop with the app closed),
 * schedules the reminders every minute from notify.json, and, when Places is on, appends a location fix every few
 * minutes to fixes.jsonl. The fixes never leave the phone: Rust turns them into stays and deletes them.
 */
class JarvisService : Service() {
    companion object {
        const val CHANNEL = "jarvis-active"
        const val NOTE_ID = 4711
        @Volatile var running = false
        fun start(ctx: Context) { ContextCompat.startForegroundService(ctx, Intent(ctx, JarvisService::class.java)) }
    }

    private val handler = Handler(Looper.getMainLooper())
    private var locating = false
    private val tick = object : Runnable {
        override fun run() {
            Reminders.reconcile(this@JarvisService)
            handler.postDelayed(this, 60_000)
        }
    }
    private val onFix = object : LocationCallback() {
        override fun onLocationResult(r: LocationResult) {
            val dir = Prefs.of(this@JarvisService).getString(Prefs.DIR, null) ?: return
            for (l in r.locations) {
                val line = JSONObject().put("t", l.time).put("lat", l.latitude).put("lon", l.longitude).put("acc", l.accuracy.toDouble())
                try { File(dir, "fixes.jsonl").appendText(line.toString() + "\n") } catch (e: Exception) { }
                Prefs.of(this@JarvisService).edit().putLong(Prefs.LAST_FIX, l.time).apply()
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!Prefs.of(this).getBoolean(Prefs.ENABLED, false)) { stopSelf(); return START_NOT_STICKY }
        val places = Prefs.of(this).getBoolean(Prefs.PLACES, false) && hasLocation()
        try {
            if (Build.VERSION.SDK_INT >= 34) {
                val type = ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE or (if (places) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0)
                startForeground(NOTE_ID, note(places), type)
            } else if (Build.VERSION.SDK_INT >= 29) {
                startForeground(NOTE_ID, note(places), if (places) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0)
            } else startForeground(NOTE_ID, note(places))
        } catch (e: Exception) { stopSelf(); return START_NOT_STICKY }
        running = true
        handler.removeCallbacks(tick); handler.post(tick)
        if (places) startLocation() else stopLocation()
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        handler.removeCallbacks(tick)
        stopLocation()
        super.onDestroy()
    }

    private fun hasLocation() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    private fun startLocation() {
        if (locating) return
        val req = LocationRequest.Builder(Priority.PRIORITY_BALANCED_POWER_ACCURACY, 5 * 60_000L)
            .setMinUpdateIntervalMillis(2 * 60_000L).build()
        try { LocationServices.getFusedLocationProviderClient(this).requestLocationUpdates(req, onFix, Looper.getMainLooper()); locating = true }
        catch (e: SecurityException) { }
    }

    private fun stopLocation() {
        if (!locating) return
        LocationServices.getFusedLocationProviderClient(this).removeLocationUpdates(onFix); locating = false
    }

    private fun note(places: Boolean): Notification {
        if (Build.VERSION.SDK_INT >= 26) {
            getSystemService(NotificationManager::class.java)
                .createNotificationChannel(NotificationChannel(CHANNEL, "JARVIS is active", NotificationManager.IMPORTANCE_MIN))
        }
        val open = packageManager.getLaunchIntentForPackage(packageName)
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentTitle("JARVIS is active")
            .setContentText(if (places) "Syncing with the laptop, reminders and places" else "Syncing with the laptop and reminders")
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setContentIntent(PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE))
            .build()
    }
}
