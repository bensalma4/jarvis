package com.bensalma4.jarvis.bg

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * The reminder notifications. Rust writes notify.json (the full list that should exist: id, at, title, body);
 * this schedules each with AlarmManager and cancels what is no longer listed. Alarms die with a reboot, so the boot
 * receiver runs this again.
 */
object Reminders {
    const val CHANNEL = "jarvis-reminders"

    fun reconcile(ctx: Context) {
        val dir = Prefs.of(ctx).getString(Prefs.DIR, null) ?: return
        val file = File(dir, "notify.json")
        val wanted = HashMap<Int, JSONObject>()
        try {
            if (file.exists()) {
                val arr = JSONArray(file.readText())
                for (i in 0 until arr.length()) { val o = arr.getJSONObject(i); wanted[o.getInt("id")] = o }
            }
        } catch (e: Exception) { return }                       // a half-written file: next time
        val prefs = Prefs.of(ctx)
        val before = JSONObject(prefs.getString(Prefs.SCHEDULED, "{}") ?: "{}")
        val am = ctx.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        val now = System.currentTimeMillis()
        val after = JSONObject()
        for (key in before.keys()) {
            val id = key.toInt()
            val keep = wanted[id]
            if (keep == null || keep.getLong("at") != before.getLong(key)) am.cancel(pending(ctx, id, null))
        }
        for ((id, o) in wanted) {
            val at = o.getLong("at")
            if (at <= now) continue
            val pi = pending(ctx, id, o)
            if (Build.VERSION.SDK_INT >= 31 && !am.canScheduleExactAlarms()) am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
            else am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
            after.put(id.toString(), at)
        }
        prefs.edit().putString(Prefs.SCHEDULED, after.toString()).apply()
    }

    private fun pending(ctx: Context, id: Int, o: JSONObject?): PendingIntent {
        val i = Intent(ctx, ReminderReceiver::class.java).setAction("com.bensalma4.jarvis.REMIND.$id")
        if (o != null) i.putExtra("id", id).putExtra("title", o.optString("title", "JARVIS")).putExtra("body", o.optString("body"))
        return PendingIntent.getBroadcast(ctx, id, i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    fun channel(ctx: Context) {
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH))
        }
    }
}

class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        Reminders.channel(ctx)
        val open = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)
        val tap = PendingIntent.getActivity(ctx, 0, open, PendingIntent.FLAG_IMMUTABLE)
        val n = NotificationCompat.Builder(ctx, Reminders.CHANNEL)
            .setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle(intent.getStringExtra("title") ?: "JARVIS")
            .setContentText(intent.getStringExtra("body") ?: "")
            .setStyle(NotificationCompat.BigTextStyle().bigText(intent.getStringExtra("body") ?: ""))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setContentIntent(tap)
            .setAutoCancel(true)
            .build()
        try { ctx.getSystemService(NotificationManager::class.java).notify(intent.getIntExtra("id", 1), n) } catch (e: SecurityException) { }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        Reminders.reconcile(ctx)
        if (Prefs.of(ctx).getBoolean(Prefs.ENABLED, false)) try { JarvisService.start(ctx) } catch (e: Exception) { }
    }
}
