package com.bensalma4.jarvis.bg

import android.content.Context
import android.content.SharedPreferences

/** What the service needs to start again on its own (after a reboot or being stopped by Android). */
object Prefs {
    const val ENABLED = "enabled"
    const val PLACES = "places"
    const val DIR = "dir"
    const val SCHEDULED = "scheduled"
    const val LAST_FIX = "lastFix"
    fun of(ctx: Context): SharedPreferences = ctx.getSharedPreferences("jarvis-bg", Context.MODE_PRIVATE)
}
