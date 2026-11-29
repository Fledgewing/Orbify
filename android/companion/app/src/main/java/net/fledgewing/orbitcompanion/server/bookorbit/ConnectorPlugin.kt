package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import java.io.File
import org.json.JSONArray
import org.json.JSONObject

object ConnectorPlugin : ConnectorInstaller {
    override fun retirementPlan(): Map<String,Any?> = mapOf(
        "plugins" to listOf("bookorbit"), "modules" to listOf("bookorbit_api"),
        "settings_key" to "bookorbit", "home_key" to homeModeKey, "retired_home_keys" to retiredHomeModeKeys.toList(), "row_count" to 1,
        "preference_overlay" to mapOf("record" to "osm_saved_plugin","guard" to mapOf("sync_forward" to 3,"sync_backward" to 3),
            "keys" to listOf("sync_forward","sync_backward","auto_sync")),
        "actions" to listOf(mapOf("id" to "bookorbit_sync_now","event" to "LibrarySyncAll","title" to "BookSync: Sync all books"),
            mapOf("id" to "bookorbit_this_book","event" to "LibraryThisBook","title" to "BookSync: This book")))
    override val minimumVersion = PluginRelease.MIN_VERSION
    override val homeModeKey = "booksync"
    override val retiredHomeModeKeys = setOf("bookorbit")
    override fun coverCacheDir(root: File) = File(root, "koreader/cache/bookorbit")
    override fun setupId(label: String): String? = when {
        label.startsWith("BookOrbit plugin") -> "plugin"
        label.startsWith("Signed in to BookOrbit") -> "signed_in"
        else -> null
    }
    override fun pluginDir() = File(Installers.pluginsDir(), PluginRelease.NAME)
    override fun version(main: String?) = PluginRelease.version(main)
    override fun needsInstall(installed: String?) = PluginRelease.needsInstall(installed)
    override fun install(): String {
        val rel = JSONObject(Updater.httpText("${PluginRelease.API}/releases/latest"))
        val tag = rel.optString("tag_name").takeIf { it.isNotEmpty() } ?: return "Library plugin has no release"
        // The release tag's koreader-plugin/bookorbit.koplugin tree (bookorbit/bookorbit publishes
        // no plugin zip asset; its plugin updater downloads from the user's own server).
        val dirList = JSONArray(Updater.httpText("${PluginRelease.API}/contents/${PluginRelease.SRC_DIR}?ref=$tag"))
        val treeSha = (0 until dirList.length()).map { dirList.getJSONObject(it) }
            .firstOrNull { it.optString("name") == PluginRelease.NAME && it.optString("type") == "dir" }?.optString("sha")
            ?: return "Library plugin $tag has no ${PluginRelease.NAME}"
        val tree = JSONObject(Updater.httpText("${PluginRelease.API}/git/trees/$treeSha?recursive=1"))
        if (tree.optBoolean("truncated")) return "Library plugin $tag: the plugin's file list was cut short; not installed"
        val entries = tree.getJSONArray("tree")
        val blobs = (0 until entries.length()).map { entries.getJSONObject(it) }.filter { it.optString("type") == "blob" }
        if (blobs.isEmpty()) return "Library plugin $tag: no plugin files"
        val parent = Installers.pluginsDir()
        if (!parent.isDirectory && !parent.mkdirs()) return "can't write to storage (koreader/plugins)"
        val staging = File(parent, PluginRelease.NAME + ".orbit-new")
        staging.deleteRecursively()
        var total = 0L
        for (b in blobs) {
            val path = b.getString("path")
            if (!PluginRelease.safePath(path)) {
                staging.deleteRecursively()
                return "Library plugin $tag: unexpected file name $path; not installed"
            }
            val url = "${PluginRelease.RAW}/$tag/${PluginRelease.SRC_DIR}/${PluginRelease.NAME}/$path"
            val bytes = Updater.httpBytes(url)
            if (PluginRelease.gitBlobSha1(bytes) != b.getString("sha")) {
                staging.deleteRecursively()
                return "Library plugin file $path failed its checksum; not installed"
            }
            val f = File(staging, path)
            f.parentFile?.mkdirs()
            f.writeBytes(bytes)
            total += bytes.size
        }
        val version = PluginRelease.version(File(staging, "main.lua").takeIf { it.isFile }?.readText())
        if (version == null) {
            staging.deleteRecursively()
            return "Library plugin $tag: no plugin main.lua; not installed"
        }
        OLog.i("plugin $version from github.com/bookorbit/bookorbit $tag: ${blobs.size} files, $total bytes, git blob ids ok")
        // Swap: old aside, new in, old gone. KOReader loads only *.koplugin folders.
        val live = pluginDir()
        val old = File(parent, PluginRelease.NAME + ".orbit-old")
        old.deleteRecursively()
        if (live.exists() && !live.renameTo(old)) {
            staging.deleteRecursively()
            return "can't replace koreader/plugins/${PluginRelease.NAME}"
        }
        if (!staging.renameTo(live)) {
            if (old.exists()) old.renameTo(live)
            staging.deleteRecursively()
            return "can't move the plugin into koreader/plugins"
        }
        old.deleteRecursively()
        return "installed BookOrbit plugin $version"
    }
}
