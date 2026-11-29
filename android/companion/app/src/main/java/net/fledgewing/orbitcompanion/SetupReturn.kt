package net.fledgewing.orbitcompanion

import android.app.Activity
import android.app.ActivityManager
import android.content.Context
import android.content.Intent

/** A navigation hold only: the existing checklist still owns its walk and row state. */
object SetupReturn {
    const val SETTINGS_REQUEST = 481
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("setup_return", Context.MODE_PRIVATE)
    fun active(ctx: Context): Boolean = prefs(ctx).getBoolean("active", false)
    fun begin(a: Activity) {
        prefs(a).edit().putBoolean("active", true).putInt("task", a.taskId).apply()
    }
    fun end(ctx: Context) {
        prefs(ctx).edit().clear().apply()
    }
    /** Prefer the original task, preserving the checklist beneath the system page. */
    fun open(ctx: Context): Boolean {
        if (!active(ctx)) return false
        val next = Intent(ctx, SetupActivity::class.java).addFlags(
            Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_NO_ANIMATION,
        )
        val taskId = prefs(ctx).getInt("task", -1)
        @Suppress("DEPRECATION")
        val task = ctx.getSystemService(ActivityManager::class.java)?.appTasks?.firstOrNull { it.taskInfo.id == taskId }
        if (task != null) {
            task.startActivity(ctx, next, null)
            task.moveToFront()
        } else {
            // Android removed the old task/process while Settings was in front.
            ctx.startActivity(next.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        return true
    }
}
