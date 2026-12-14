package com.bensalma4.jarvis.bg

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.content.ContextCompat
import app.tauri.PermissionState
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.Permission
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin

@InvokeArg
class StartArgs {
    var dir: String? = null
    var places: Boolean = false
}

/** The page's handle on the background: start/stop the service, its status, and a refresh of the reminders. */
@TauriPlugin(
    permissions = [
        Permission(strings = [Manifest.permission.POST_NOTIFICATIONS], alias = "notifications"),
        Permission(strings = [Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION], alias = "location"),
        Permission(strings = [Manifest.permission.ACCESS_BACKGROUND_LOCATION], alias = "backgroundLocation"),
    ]
)
class BackgroundPlugin(private val activity: Activity) : Plugin(activity) {
    @Command
    fun start(invoke: Invoke) {
        val args = invoke.parseArgs(StartArgs::class.java)
        val ctx = activity.applicationContext
        Prefs.of(ctx).edit()
            .putBoolean(Prefs.ENABLED, true)
            .putBoolean(Prefs.PLACES, args.places)
            .apply { args.dir?.let { putString(Prefs.DIR, it) } }
            .apply()
        JarvisService.start(ctx)
        invoke.resolve(status(ctx))
    }

    @Command
    fun stop(invoke: Invoke) {
        val ctx = activity.applicationContext
        Prefs.of(ctx).edit().putBoolean(Prefs.ENABLED, false).apply()
        ctx.stopService(Intent(ctx, JarvisService::class.java))
        invoke.resolve(status(ctx))
    }

    @Command
    fun status(invoke: Invoke) { invoke.resolve(status(activity.applicationContext)) }

    /** The page changed the reminders: schedule them now instead of at the service's next minute. */
    @Command
    fun refresh(invoke: Invoke) {
        Reminders.reconcile(activity.applicationContext)
        invoke.resolve(status(activity.applicationContext))
    }

    private fun status(ctx: Context): JSObject {
        val p = Prefs.of(ctx)
        val o = JSObject()
        o.put("enabled", p.getBoolean(Prefs.ENABLED, false))
        o.put("running", JarvisService.running)
        o.put("places", p.getBoolean(Prefs.PLACES, false))
        o.put("notifications", Build.VERSION.SDK_INT < 33 || granted(ctx, Manifest.permission.POST_NOTIFICATIONS))
        o.put("location", granted(ctx, Manifest.permission.ACCESS_FINE_LOCATION) || granted(ctx, Manifest.permission.ACCESS_COARSE_LOCATION))
        o.put("backgroundLocation", Build.VERSION.SDK_INT < 29 || granted(ctx, Manifest.permission.ACCESS_BACKGROUND_LOCATION))
        o.put("lastFix", p.getLong(Prefs.LAST_FIX, 0L))
        return o
    }

    private fun granted(ctx: Context, perm: String) =
        ContextCompat.checkSelfPermission(ctx, perm) == android.content.pm.PackageManager.PERMISSION_GRANTED
}
