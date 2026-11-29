// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.view.WindowManager
import android.widget.LinearLayout
import android.text.InputType

/** Inline setup surfaces use the existing neutral account worker and recommendation choices. */
class SetupInline(private val activity: SetupActivity, private val redraw: () -> Unit) {
    private val session = SetupSession(activity)
    var surface: String?
        get() = session.surface
        set(value) { session.surface = value }
    private var definitions: List<Map<*, *>> = emptyList()
    private var review: RecommendedReview? = null
    private var serverDraft = ""
    private var userDraft = ""
    private var message: String
        get() = session.accountMessage
        set(value) { session.accountMessage = value }
    companion object {
        @Volatile private var signingIn = false
        private var visible: java.lang.ref.WeakReference<SetupInline>? = null
    }
    init { visible = java.lang.ref.WeakReference(this) }
    fun account() { surface = "account"; message = ""; redraw() }
    private var loadingDefinitions = false
    private var requestedDefinitions = false
    fun recommendations() {
        loadingDefinitions = true
        requestedDefinitions = true
        surface = "recommendations"
        LibraryAccount.recommendedSettings(activity, mapOf("definitions" to true)) { result, error ->
            if (surface != "recommendations" || activity.isDestroyed) return@recommendedSettings
            loadingDefinitions = false
            definitions = (result?.get("items") as? List<*>)?.filterIsInstance<Map<*, *>>().orEmpty()
            // File parsing belongs on the worker, never in the checklist paint.
            kotlin.concurrent.thread(isDaemon = true, name = "setup-review") {
                review = RecommendedPages.read()
                activity.runOnUiThread { message = if (error == null) "" else "Could not prepare settings. Tap Review to retry."; redraw() }
            }
        }
        redraw()
    }
    fun draw(root: LinearLayout) {
        val a = activity
        if (surface == "account" && LibraryAccount.state()["signedIn"] == true) surface = null
        if (surface == "recommendations" && definitions.isEmpty() && !loadingDefinitions && !requestedDefinitions) recommendations()
        when (surface) {
            "account" -> {
                a.window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                root.addView(ChecklistUi.section(a, "Server account · optional"))
                fun field(hint: String, type: Int) = Ui.input(a).apply {
                    this.hint = hint; inputType = type; isSaveEnabled = false; setSingleLine(); root.addView(this)
                }
                val server = field("Server address", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI).apply { setText(serverDraft) }
                val username = field("Username", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS).apply { setText(userDraft) }
                val password = field("Password", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
                root.addView(Ui.button(a, if (signingIn) "Signing in…" else if (message.isEmpty()) "Sign in" else "Retry", solid = true) {
                    if (!signingIn) {
                        val secret = CharArray(password.length()) { password.text[it] }
                        val address = server.text.toString(); val user = username.text.toString(); password.text.clear()
                        serverDraft = address; userDraft = user
                        signingIn = true
                        server.isEnabled = false; username.isEnabled = false; password.isEnabled = false
                        val owner = session.id
                        LibraryAccount.signIn(a, address, user, secret) { error ->
                            signingIn = false
                            if (owner != session.id) return@signIn
                            if (error == null) surface = null
                            message = if (error == null) "" else "Could not sign in. Check the address and login, then Retry."
                            visible?.get()?.let { if (!it.activity.isDestroyed) it.redraw() }
                        }
                    }
                })
                root.addView(Ui.text(a, "Signing in fills only empty sync and OPDS logins. Logins you entered separately stay.", 17f))
                root.addView(Ui.button(a, "Leave account off") { surface = null; redraw() })
            }
            "recommendations" -> {
                root.addView(ChecklistUi.section(a, "Recommended settings"))
                root.addView(Ui.text(a, "Choices are prepared here. KOReader checks the actual values on first start, saves backups before changes, and keeps Undo available.", 17f))
                review?.let { prior -> root.addView(Ui.text(a, "Existing values were last reported ${Ui.clock(a, prior.at)}. KOReader checks them again on first start.", 17f)) }
                val queued = SettingsStore.get(a, "recommended_choice")
                definitions.forEach { item ->
                    val id = item["id"] as? String ?: return@forEach
                    val known = review?.items?.firstOrNull { it.id == id }
                    val selected = SettingsUi.choiceFor(queued, id)
                    root.addView(Ui.row(a, item["label"]?.toString().orEmpty(), known?.let { it.stateLine + if (it.state == "applied") " · was: ${it.was}" else "" } ?: "${item["prepared_line"]?.toString().orEmpty()} · Prepared for first start; current value not yet checked"))
                    for ((value, label) in listOf("ours" to "Use BookSync's", "mine" to "Keep mine", "undo" to "Undo")) {
                        if (known != null && value !in known.offers || known == null && value == "undo") continue
                        root.addView(Ui.button(a, label + if (selected == value) " ✓" else "") {
                            SettingsStore.set(a, "recommended_choice", SettingsUi.withChoice(queued, id, value), "setup review"); redraw()
                        })
                    }
                }
                if (definitions.isNotEmpty()) root.addView(Ui.button(a, "Save choices", solid = true) {
                    SetupSession(a).reviewed(); surface = null; redraw()
                })
                if (definitions.isEmpty() && message.isNotEmpty()) root.addView(Ui.button(a, "Retry") { recommendations() })
                root.addView(Ui.button(a, "Back to steps") { surface = null; redraw() })
            }
        }
        if (surface != null && message.isNotEmpty()) root.addView(Ui.text(a, message, 17f))
    }
}
