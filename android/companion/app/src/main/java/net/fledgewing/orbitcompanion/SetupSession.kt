// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.content.Context
import org.json.JSONArray
import java.util.UUID

/** Durable navigation ownership. Requests are recorded before leaving the activity; a resumed
 * activity never repeats one. Only an explicit row action retries a denied/cancelled step. */
class SetupSession(ctx: Context) {
    private val store = ctx.applicationContext.getSharedPreferences("setup_session", Context.MODE_PRIVATE)
    val id: String get() = store.getString("id", "").orEmpty()
    val taskId: Int get() = store.getInt("task_id", -1)
    fun attach(taskId: Int) { if (this.taskId != taskId) check(store.edit().putInt("task_id", taskId).commit()) }
    val active: Boolean get() = store.getBoolean("active", false)
    val saved: Boolean get() = store.getBoolean("saved", false)
    val ids: List<String> get() = runCatching { JSONArray(store.getString("ids", "[]")).let { a -> (0 until a.length()).map { a.getString(it) } } }.getOrDefault(emptyList())
    val attempted: Set<String> get() = store.getStringSet("attempted", emptySet()).orEmpty().toSet()
    var surface: String?
        get() = store.getString("surface", null)
        set(value) { check(store.edit().putString("surface", value).commit()) }
    var accountMessage: String
        get() = store.getString("account_message", "").orEmpty()
        set(value) { check(store.edit().putString("account_message", value).commit()) }
    val createdAt get() = store.getLong("created", 0L)
    val confirmationAfter get() = maxOf(createdAt, store.getLong("saved_at", 0L))
    val token: String get() = if (saved) store.getString("token", "").orEmpty() else ""
    val confirmed: Boolean get() = token.isNotEmpty() && store.getString("reported_token", "") == token
    fun report(token: String?, version: String?): Boolean {
        if (token.isNullOrEmpty() || token != this.token || version != BuildConfig.VERSION_NAME || confirmed) return false
        check(store.edit().putString("reported_token", token).commit()); return true
    }
    val current: String get() = store.getString("current", "").orEmpty()
    val currentIndex: Int get() = if (current == "server_account") ids.indexOf("recommended").coerceAtLeast(0) else ids.indexOf(current)
    val reviewSaved get() = store.getBoolean("review_saved", false)
    fun plan(rows: List<Check>, ignored: Set<String>): List<String> = rows.filter {
        !it.optional && !it.advisory && !it.info && it.id !in ignored && it.id !in SetupAttention.INFO_ONLY &&
            (!it.done || it.pending) && !(it.id == "patch" && it.done)
    }.sortedBy { Checklist.NEED_ORDER.indexOf(it.id.substringBefore(':')).let { n -> if (n < 0) 999 else n } }.map { it.id.substringBefore(':') }.distinct()
    fun prepare(rows: List<Check>, ignored: Set<String>) {
        if (id.isNotEmpty()) {
            if (!saved) {
                val extra = plan(rows, ignored).filter { it !in ids }
                if (extra.isNotEmpty()) check(store.edit().putString("ids", JSONArray(ids + extra).toString()).commit())
            }
            return
        }
        check(store.edit().putString("id", UUID.randomUUID().toString()).putLong("created", System.currentTimeMillis()).putString("ids", JSONArray(plan(rows, ignored)).toString()).commit())
    }
    fun start() { check(store.edit().putBoolean("active", true).putBoolean("saved", false).commit()) }
    fun request(row: String, key: String = row) { check(store.edit().putString("current", row).putStringSet("attempted", attempted + key).commit()) }
    fun reviewed() { check(store.edit().putBoolean("review_saved", true).commit()) }
    fun save() { check(store.edit().putBoolean("saved", true).putLong("saved_at", System.currentTimeMillis()).putString("token", UUID.randomUUID().toString()).remove("reported_token").commit()) }
    fun leave() { check(store.edit().putBoolean("active", false).commit()) }
    fun restartPlan() { check(store.edit().clear().commit()) }
    companion object {
        fun owns(ctx: Context) = SetupSession(ctx).active
        fun returnHome(ctx: Context): Boolean {
            val owner = SetupSession(ctx)
            if (!owner.active) return false
            val next = android.content.Intent(ctx, SetupActivity::class.java)
                .addFlags(android.content.Intent.FLAG_ACTIVITY_CLEAR_TOP or android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP)
            // HOME has a separate affinity; NEW_TASK would create a second checklist and
            // leave Android's permission page over the original app-icon task.
            @Suppress("DEPRECATION") // persistentId remains available on Android 8/9 too.
            val task = ctx.getSystemService(android.app.ActivityManager::class.java)?.appTasks.orEmpty()
                .firstOrNull { runCatching { it.taskInfo.persistentId == owner.taskId }.getOrDefault(false) }
            if (task != null && runCatching { task.startActivity(ctx, next, null) }.isSuccess) return true
            if (ctx !is android.app.Activity || ctx is HomeActivity) {
                next.setClass(ctx, StatusActivity::class.java)
                    .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ctx.startActivity(next)
            return true
        }
    }
}
