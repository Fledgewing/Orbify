// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.content.Context
import android.os.Looper
import java.io.File

/** Only compiled by setup_build.py into a disposable emulator APK. Network acquisition is
 * replaced with deterministic local bytes. Production worker, permission and installer callbacks run. */
object SetupInstallFixture {
    private fun worker() { check(Looper.myLooper() != Looper.getMainLooper()) }
    fun koreader(ctx: Context): String {
        worker()
        val apk = File(ctx.filesDir,"setup-reader.apk")
        ctx.assets.open("setup-reader.apk").use { input -> apk.outputStream().use { input.copyTo(it) } }
        check(KoreaderRelease.OFFICIAL_CERT in Updater.signers(ctx.packageManager, apk.path, null))
        Updater.installApk(ctx, apk, Koreader.PKG, "2026.07.1", interactive=true, key=Installers.KOREADER)
        return "installing KOReader 2026.07.1"
    }
    fun connector(): String {
        worker()
        val dir = Installers.pluginDir().apply { mkdirs() }
        // Synthetic retirement-only connector. The owned reader talks to the fixture adapter.
        File(dir,"main.lua").writeText("local PLUGIN_VERSION = \"${ServerAdapters.connector.minimumVersion}\"\nreturn {disabled=true}\n")
        return "installed library plugin"
    }
    fun patch(ctx: Context): String {
        worker()
        val zip=File(ctx.cacheDir,"setup-plugin.zip")
        ctx.assets.open("setup-plugin.zip").use { input -> zip.outputStream().use { input.copyTo(it) } }
        val stage=File(Installers.pluginsDir(),"setup-plugin-staging")
        check(PatchInstaller.unpack(zip,stage)==null)
        check(PatchFile.version(File(stage,"main.lua").readText())==BuildConfig.VERSION_NAME)
        val live=PatchInstaller.pluginDir()
        check(!live.exists() || live.deleteRecursively());check(stage.renameTo(live));zip.delete()
        return "installed v${BuildConfig.VERSION_NAME}"
    }
}
