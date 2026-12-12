// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import java.io.File
import java.security.MessageDigest

/** W31: a single, byte-preserving repair from KOReader's own pre-change backup.
 * Never execute Lua, infer a default, restore horizontal margins, or replace whole settings tables.
 */
object StatusMarginRepair {
    private val queued = java.util.concurrent.atomic.AtomicBoolean()
    @Volatile private var closedReported = false
    @Volatile private var finished = false

    private var bookEpoch = 0L
    private var footerNotified = false
    @Synchronized fun bookOpened() { bookEpoch++; closedReported = false; finished = false }

    /** Never repair a loaded sidecar: KOReader would later save its stale in-memory values. */
    @Synchronized fun schedule(ctx: android.content.Context, reportedClosed: Boolean = false) {
        if (reportedClosed) closedReported = true
        if (finished || !queued.compareAndSet(false, true)) return
        val app = ctx.applicationContext
        val epoch = bookEpoch
        BulkWork.executor.execute {
            try {
                val prefs = Prefs(app)
                val complete = run(android.os.Environment.getExternalStorageDirectory(),
                    BulkWork::checkpoint, OLog::i, globalRepair = { before, after, token ->
                        if (!footerNotified) { Worker.nativeFooterRepair(before, after, token); footerNotified = true }
                    }) { closedReported && prefs.koreaderBook == "0" }
                synchronized(this) { finished = complete && epoch == bookEpoch }
            } catch (e: Exception) {
                OLog.w("status repair: deferred", e)
            } finally { queued.set(false) }
        }
    }

    internal val bookKeys = setOf("copt_t_page_margin", "copt_b_page_margin", "copt_sync_t_b_page_margins")
    // The only global key written by the old status controller (onToggleFooterMode).
    internal val footerKeys = setOf("reader_footer_mode")
    private data class Token(val text: String, val start: Int, val end: Int)
    private data class Entry(val start: Int, val end: Int, val value: String)
    private data class Table(val entries: Map<String, Entry>, val end: Int)

    /** Tokenize without evaluating anything, including comments, escaped and long Lua strings. */
    private fun tokens(s: String): List<Token> {
        val out = ArrayList<Token>()
        var i = 0
        // A Lua long bracket "[", "="*, "[" opens at [at]. Scanned by hand: Android's ICU regex
        // copies the whole input for every matcher and region, so one regex probe per "[" made
        // tokenizing a large settings.reader.lua quadratic (minutes on an e-reader).
        fun longEnd(at: Int): Int? {
            if (at >= s.length || s[at] != '[') return null
            var open = at + 1
            while (open < s.length && s[open] == '=') open++
            if (open >= s.length || s[open] != '[') return null
            val level = open - at - 1
            val end = s.indexOf("]" + "=".repeat(level) + "]", open + 1)
            require(end >= 0)
            return end + level + 2
        }
        while (i < s.length) {
            val start = i
            when {
                s[i].isWhitespace() -> { i++; continue }
                s.startsWith("--", i) -> { i = longEnd(i + 2) ?: s.indexOf('\n', i).let { if (it < 0) s.length else it }; continue }
                s[i] == '"' || s[i] == '\'' -> {
                    val quote = s[i++]
                    while (i < s.length && s[i] != quote) { if (s[i] == '\\') i++; i++ }
                    require(i < s.length); i++
                }
                s[i] == '[' && longEnd(i) != null -> i = longEnd(i)!!
                s[i].isLetterOrDigit() || s[i] in "_+-." -> {
                    i++; while (i < s.length && (s[i].isLetterOrDigit() || s[i] in "_+-.")) i++
                }
                else -> i++
            }
            out.add(Token(s.substring(start, i), start, i))
        }
        return out
    }

    private fun table(s: String, keys: Set<String>): Table? = runCatching {
        val t = tokens(s)
        require(t.size >= 3 && t[0].text == "return" && t[1].text == "{")
        var depth = 0
        var end = -1
        val entries = linkedMapOf<String, Entry>()
        for (i in 1 until t.size) {
            val tok = t[i]
            if (tok.text == "{") depth++
            if (tok.text == "}") { depth--; if (depth == 0) { require(i == t.lastIndex); end = tok.start } }
            require(depth >= 0)
            if (depth != 1 || tok.text != "[" || i + 4 >= t.size) continue
            val key = t[i+1].text.removeSurrounding("\"").removeSurrounding("'")
            if (key !in keys) continue
            require(t[i+2].text == "]" && t[i+3].text == "=")
            val value = t[i+4]
            require(value.text in setOf("true", "false", "nil") || value.text.toDoubleOrNull()?.isFinite() == true)
            val next = t.getOrNull(i+5)
            require(next?.text in setOf(",", ";", "}"))
            require(key !in entries)
            entries[key] = Entry(tok.start, if (next?.text in setOf(",", ";")) next!!.end else value.end, value.text)
        }
        require(depth == 0 && end >= 0)
        Table(entries, end)
    }.getOrNull()

    /** Extract one top-level literal table without evaluating or decoding unrelated settings.
     * Reuses the byte-preserving tokenizer; duplicate keys and executable selected values fail closed. */
    internal fun literalTable(source: String, key: String): String? = runCatching {
        val t=tokens(source)
        require(t.size>=3 && t[0].text=="return" && t[1].text=="{")
        var depth=0
        var result: String?=null
        for (i in 1 until t.size) {
            val token=t[i]
            if (depth==1 && token.text=="[" && i+4<t.size &&
                t[i+1].text.removeSurrounding("\"").removeSurrounding("'")==key) {
                require(result==null && t[i+2].text=="]" && t[i+3].text=="=" && t[i+4].text=="{")
                var nested=0
                var end=-1
                for (j in i+4 until t.size) {
                    if (t[j].text=="{") nested++
                    require(nested<=40)
                    if (t[j].text=="}") { nested--; if (nested==0) { end=j; break } }
                }
                require(end>=0 && t.getOrNull(end+1)?.text in setOf(",",";","}"))
                result=source.substring(t[i+4].start,t[end].end)
            }
            if (token.text=="{") depth++
            if (token.text=="}") { depth--; if (depth==0) require(i==t.lastIndex) }
            require(depth>=0)
        }
        require(depth==0)
        result
    }.getOrNull()

    /** Select scalar strings without decoding a native plugin's potentially large cached catalog.
     * Unrelated nested values are tokenized, never evaluated or materialized. */
    internal fun stringFields(source: String, keys: Set<String>): Map<String, String>? = runCatching {
        val t = tokens(source)
        require(t.first().text == "{" && t.last().text == "}")
        val result = mutableMapOf<String, String>()
        var depth = 0
        for (i in t.indices) {
            val token = t[i]
            if (depth == 1 && token.text == "[" && i + 5 < t.size) {
                val key = tokenKey(t[i + 1].text)
                if (key in keys) {
                    require(key !in result && t[i + 2].text == "]" && t[i + 3].text == "=")
                    val value = t[i + 4].text
                    require(value.length <= 16384 && t[i + 5].text in setOf(",", ";", "}"))
                    result[key] = LuaValue.parse(value.toByteArray(Charsets.ISO_8859_1)) as? String ?: error("not a string")
                }
            }
            if (token.text == "{") depth++
            if (token.text == "}") { depth--; if (depth == 0) require(i == t.lastIndex) }
            require(depth in 0..40)
        }
        require(depth == 0)
        result
    }.getOrNull()

    private fun tokenKey(value: String) = value.removeSurrounding("\"").removeSurrounding("'")

    /** null = unreadable/nonliteral source; an unchanged string = nothing to restore. */
    internal fun restore(current: String, old: String, keys: Set<String>): String? {
        val now = table(current, keys) ?: return null
        val before = table(old, keys) ?: return null
        val edits = ArrayList<Triple<Int, Int, String>>()
        val additions = StringBuilder()
        for (key in keys) {
            val n = now.entries[key]; val b = before.entries[key]
            if (n?.value == b?.value) continue
            if (n != null) edits.add(Triple(n.start, n.end, b?.let { "[\"$key\"] = ${it.value}," } ?: ""))
            else if (b != null) additions.append("\n[\"$key\"] = ${b.value},\n")
        }
        // KOReader dumps trailing commas. Refuse insertion after an unterminated last field.
        if (additions.isNotEmpty()) {
            val prefix = tokens(current.substring(0, now.end)).last().text
            if (prefix !in setOf("{", ",", ";")) return null
            edits.add(Triple(now.end, now.end, additions.toString()))
        }
        var result = current
        for ((start, end, replacement) in edits.sortedByDescending { it.first }) result = result.replaceRange(start, end, replacement)
        return result
    }

    fun run(root: File, checkpoint: () -> Unit, log: (String) -> Unit, target: File? = null, globalRepair: (String, String, String) -> Unit = { _, _, _ -> }, canApply: () -> Boolean = { true }): Boolean {
        val base = root.canonicalFile
        val done = File(base, "koreader/settings/booksync-w31-repair.done")
        var deferred = false
        val seen = HashSet<String>()
        fun walk(dir: File) {
            checkpoint()
            if (dir.canonicalFile != dir.absoluteFile || !seen.add(dir.path)) return
            val files = target?.let { arrayOf(it.canonicalFile) } ?: dir.listFiles() ?: error("repair folder unavailable")
            for (file in files) {
                checkpoint()
                if (file.canonicalFile != file.absoluteFile) continue
                if (file.isDirectory) {
                    // Android app-private trees cannot contain KOReader's external sidecars.
                    if (file.name != "Android") walk(file)
                    continue
                }
                if (target != null && file != target.canonicalFile) continue
                val global = file == File(base, "koreader/settings.reader.lua")
                if (!global && !(dir.name.endsWith(".sdr") && file.name.matches(Regex("metadata\\..+\\.lua")))) continue
                val snapshot = File(file.path + ".booksync-w31.old")
                val old = snapshot.takeIf { it.isFile } ?: File(file.path + ".old")
                val marker = File(file.path + ".booksync-w31.done")
                if (marker.exists() && target != null) log("status repair: selected sidecar already checked")
                if (marker.exists() && !global) continue
                if (!old.isFile && target != null) log("status repair: selected sidecar has no recovery backup")
                if (!old.isFile || old.canonicalFile != old.absoluteFile
                    || snapshot.canonicalFile != snapshot.absoluteFile) continue
                // Bounded reads; unsupported files stay untouched and can be recovered manually.
                if (file.length() > 16 * 1024 * 1024 || old.length() > 16 * 1024 * 1024) continue
                val backup = File(file.path + ".booksync-before-w31")
                val bytes = file.readBytes()
                val text = String(bytes, Charsets.ISO_8859_1)
                val keys = if (global) footerKeys else bookKeys + footerKeys
                val oldBytes = old.readBytes()
                val oldText = String(oldBytes, Charsets.ISO_8859_1)
                val repaired = restore(text, oldText, keys)
                val id = MessageDigest.getInstance("SHA-256").digest(file.path.toByteArray()).take(6).joinToString("") { "%02x".format(it) }
                fun notifyGlobal() {
                    if (!global || !backup.isFile || backup.canonicalFile != backup.absoluteFile || backup.length() > 16 * 1024 * 1024) return
                    val before = table(backup.readText(Charsets.ISO_8859_1), footerKeys) ?: return
                    val after = table(oldText, footerKeys) ?: return
                    val b = before.entries["reader_footer_mode"]?.value ?: "nil"
                    val a = after.entries["reader_footer_mode"]?.value ?: "nil"
                    if (a != b) globalRepair(b, a, "$id:$b:$a")
                }
                if (marker.exists()) { notifyGlobal(); continue }
                if (repaired == null) { log("status repair $id: unsupported settings; left untouched"); continue }
                checkpoint()
                // Preserve the recovery source before a loaded book can rotate .old on
                // close. Capturing a backup does not change any native settings file.
                if (!canApply()) {
                    if (repaired != text && !snapshot.exists()) snapshot.writeBytes(oldBytes)
                    deferred = true
                    continue
                }
                // A native save during the scan invalidates the comparison; retry next startup.
                check(file.readBytes().contentEquals(bytes)) { "settings changed during repair" }
                val tmp = File(file.path + ".booksync-w31.tmp")
                if (backup.canonicalFile != backup.absoluteFile || tmp.canonicalFile != tmp.absoluteFile) continue
                // A prior attempt reached the write stage. Different current bytes mean
                // it applied already, or the user saved since: never replay over that save.
                if (backup.exists() && !backup.readBytes().contentEquals(bytes)) {
                    notifyGlobal()
                    marker.writeText("already applied or subsequently changed\n")
                    log("status repair $id: retained subsequent settings")
                    continue
                }
                if (repaired != text) {
                    if (!backup.exists()) backup.writeBytes(bytes)
                    if (!snapshot.exists()) snapshot.writeBytes(oldBytes)
                    tmp.writeText(repaired, Charsets.ISO_8859_1)
                    checkpoint()
                    if (!canApply()) {
                        if (!snapshot.exists()) snapshot.writeBytes(oldBytes)
                        tmp.delete()
                        deferred = true
                        continue
                    }
                    check(file.readBytes().contentEquals(bytes)) { "settings changed before replacement" }
                    check(tmp.renameTo(file))
                    val was = table(text, keys)!!.entries
                    val restored = table(repaired, keys)!!.entries
                    val changes = keys.sorted().filter { was[it]?.value != restored[it]?.value }
                        .joinToString(", ") { "$it:${was[it]?.value ?: "unset"}->${restored[it]?.value ?: "unset"}" }
                    log("status repair $id: restored $changes from .old; original saved")
                }
                notifyGlobal()
                marker.writeText("checked\n")
            }
        }
        log("status repair: ${if (target == null) "scan" else "selected sidecar scan"} started")
        walk(target?.canonicalFile?.parentFile ?: base)
        if (deferred) {
            log("status repair: recovery backups captured; waiting for a closed-book report")
            return false
        }
        if (target == null) {
            done.parentFile?.mkdirs()
            done.writeText("complete\n")
        }
        log("status repair: complete")
        return true
    }
}
