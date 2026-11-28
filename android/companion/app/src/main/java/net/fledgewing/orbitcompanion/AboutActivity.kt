package net.fledgewing.orbitcompanion

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.LinearLayout
import org.json.JSONObject

/** Public, including while Settings is locked. The shared notice ships in the APK. */
class AboutActivity : EinkActivity() {
    override val pinPage = PinPage.NEUTRAL

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val credits = JSONObject(assets.open("about_credits.json").bufferedReader().use { it.readText() })
        val root = page()
        root.addView(Ui.header(this, "About BookSync", "‹ Back") { finish() })
        root.addView(Ui.text(this, "BookSync ${BuildConfig.VERSION_NAME}", 21f, bold = true))
        val paragraphs = credits.getJSONArray("paragraphs")
        // BookSync's independence and licences are outside the upstream credit.
        for (i in listOf(0, 4)) {
            root.addView(Ui.text(this, paragraphs.getString(i), 18f))
            root.addView(Ui.gap(this, 12))
        }
        val credit = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val inset = Ui.dp(this@AboutActivity, 16)
            setPadding(inset, inset, inset, inset)
            background = Ui.box(this@AboutActivity, Ui.PAPER, radiusDp = 0)
            addView(Ui.text(this@AboutActivity, credits.getString("project"), 21f, bold = true))
        }
        for (i in 1..3) {
            credit.addView(Ui.gap(this, 12))
            credit.addView(Ui.text(this, paragraphs.getString(i), 18f))
            if (i == 1) {
                credit.addView(Ui.row(this, credits.getString("url"), null, Ui.value(this, "›"), onClick = {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(credits.getString("url"))))
                }).apply { tag = "bookorbit-credit" })
            }
        }
        root.addView(credit)
        root.addView(Ui.gap(this, 12))
        root.addView(Ui.row(this, "Open-source licenses", null, Ui.value(this, "›"), onClick = {
            startActivity(Intent(this, LicensesActivity::class.java))
        }))
    }
}
