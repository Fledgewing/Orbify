package net.fledgewing.orbitcompanion

import android.content.Intent
import android.net.Uri
import android.os.Bundle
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
        // BookSync's notice stays above the separately attributed upstream notice.
        root.addView(Ui.text(this, paragraphs.getString(0), 18f))
        root.addView(Ui.gap(this, 12))
        root.addView(Ui.text(this, paragraphs.getString(4), 18f))
        root.addView(Ui.gap(this, 20))
        val bookOrbit = Ui.card(this).apply { tag = "bookorbit-notice" }
        bookOrbit.addView(Ui.text(this, "BookOrbit", 21f, bold = true))
        bookOrbit.addView(Ui.gap(this, 12))
        bookOrbit.addView(Ui.text(this, paragraphs.getString(1), 18f))
        bookOrbit.addView(Ui.row(this, credits.getString("url"), null, Ui.value(this, "›"), onClick = {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(credits.getString("url"))))
        }).apply { tag = "bookorbit-credit" })
        for (i in 2..3) {
            bookOrbit.addView(Ui.gap(this, 12))
            bookOrbit.addView(Ui.text(this, paragraphs.getString(i), 18f))
        }
        root.addView(bookOrbit)
        root.addView(Ui.gap(this, 12))
        root.addView(Ui.row(this, "Open-source licenses", null, Ui.value(this, "›"), onClick = {
            startActivity(Intent(this, LicensesActivity::class.java))
        }))
    }
}
