// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.content.Context
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SetupSessionTest {
    @Test fun permissionAttemptAndOwnershipSurviveProcessRecreationWithoutSecrets() {
        val app = RuntimeEnvironment.getApplication()
        app.getSharedPreferences("setup_session", Context.MODE_PRIVATE).edit().clear().commit()
        val session = SetupSession(app)
        fun row(id: String, pending: Boolean = false) = Check(id, false, "", pending = pending, id = id) {}
        session.prepare(listOf(row("admin"), row("recommended", true), row("files"), row("home")), emptySet())
        val expected = listOf("files", "recommended", "home", "admin")
        assertEquals(expected, session.ids)
        session.attach(42); session.start(); session.request("files")
        val restored = SetupSession(app)
        assertTrue(restored.active); assertEquals(session.id, restored.id)
        assertEquals(42,restored.taskId)
        assertEquals(expected, restored.ids); assertEquals(setOf("files"), restored.attempted)
        restored.request("server_account")
        assertEquals(1, restored.currentIndex)
        assertEquals(expected, restored.ids)
        restored.prepare(listOf(row("notifications")), emptySet())
        assertEquals(expected + "notifications", restored.ids)
        restored.save(); assertTrue(SetupSession(app).saved)
        restored.leave(); assertFalse(SetupSession.owns(app))
    }
    @Test fun onlyTheCurrentSaveTokenAndExactBundleCanConfirmSetup() {
        val app=RuntimeEnvironment.getApplication()
        val session=SetupSession(app);session.restartPlan();session.prepare(emptyList(),emptySet());session.save()
        val old=session.token
        assertFalse(session.report("another-session",BuildConfig.VERSION_NAME))
        assertFalse(session.report(old,"99.0.0"));assertFalse(session.confirmed)
        assertTrue(session.report(old,BuildConfig.VERSION_NAME));assertTrue(SetupSession(app).confirmed)
        session.save();assertFalse(session.confirmed)
        assertFalse(session.report(old,BuildConfig.VERSION_NAME))
        assertTrue(session.report(session.token,BuildConfig.VERSION_NAME))
    }
    @Test fun coldSetupIncludesRecommendationReviewBeforeAnyReaderReport() {
        val app=RuntimeEnvironment.getApplication()
        SettingsStore.useSchema(SettingsSchema.parse(java.io.File("../../../shared/settings/schema.json").readText()))
        app.getSharedPreferences("setup_session", Context.MODE_PRIVATE).edit().clear().commit()
        Prefs(app).mode=OrbitMode.FULL
        Prefs(app).patchVersionSeen=""
        Prefs(app).reportRecommended=""
        val rows=Setup.checks(app)
        val review=rows.single { it.id=="recommended" }
        assertFalse(review.done);assertFalse(review.pending)
        assertTrue("review is known before first start", "recommended" in SetupSession(app).plan(rows, emptySet()))
        assertEquals(1,rows.count { it.id=="server_account" })
        assertFalse(rows.any { it.id=="signed_in" })
    }
    @Test fun upgradeReportSettlesPluginDespiteAnUnconfirmedOldSetupSession() {
        val app=RuntimeEnvironment.getApplication()
        SettingsStore.useSchema(SettingsSchema.parse(java.io.File("../../../shared/settings/schema.json").readText()))
        val session=SetupSession(app);session.restartPlan();session.prepare(emptyList(),emptySet());session.save();session.leave()
        val file=PatchInstaller.file();file.parentFile!!.mkdirs()
        val previous=file.takeIf { it.exists() }?.readBytes()
        try {
            file.writeText("local PATCH_VERSION = \"${BuildConfig.VERSION_NAME}\"")
            val prefs=Prefs(app);prefs.mode=OrbitMode.FULL;prefs.patchVersionSeen=BuildConfig.VERSION_NAME
            prefs.patchSeenAt=0;prefs.reportRecommended=""
            StatusFile.onReport(app,android.content.Intent().putExtra("sender",Contract.PATCH_SENDER)
                .putExtra("patch_version",BuildConfig.VERSION_NAME).putExtra("signed_in","1").putExtra("recommended","none"))
            assertFalse(session.confirmed) // plugin health does not forge a setup-save receipt
            val rows=Setup.checks(app)
            assertTrue(rows.single { it.id=="patch" }.done)
            assertFalse(rows.single { it.id=="patch" }.pending)
            assertFalse(rows.single { it.id=="recommended" }.pending)
            assertTrue(rows.single { it.id=="recommended" }.done)
            assertFalse(rows.any { it.detail.contains("open KOReader once") })
        } finally { if(previous==null) file.delete() else file.writeBytes(previous) }
    }
    @Test fun exactBundleIdentityCoversBothDirectionsAndMissingFiles() {
        assertEquals(PatchRowState.OUTDATED, PatchRow.state("0.13.0", "0.13.0", "0.12.1"))
        assertEquals(PatchRowState.RESTART, PatchRow.state("0.12.1", "0.13.0", "0.12.1"))
        assertEquals(PatchRowState.RESTART, PatchRow.state("0.12.1", "0.11.4", "0.12.1"))
        assertEquals(PatchRowState.MISSING, PatchRow.state(null, "0.12.1", "0.12.1"))
        assertEquals(PatchRowState.CURRENT, PatchRow.state("0.12.1", "0.12.1", "0.12.1"))
    }
}
