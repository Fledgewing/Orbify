// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import java.io.File

/** Read-only compatibility for existing catalog accounts. Never executes Lua, changes a login,
 * reassigns a catalog, persists a credential or activates any position/lifecycle writer. */
internal object LegacyCoverSource {
    class Account(val owner: String,val credentials: CacheWorker.Creds) {
        override fun toString() = "CoverAccount(redacted)"
    }
    private class Parsed(val path: String, val size: Int, val crc: Long, val account: Account?)
    private var last: Parsed? = null
    /** Adapter state, identity and lifecycle import all ask for this per call; KOReader's
     * settings file is megabytes after 0.11.4. Parse a given byte content once. */
    @Synchronized fun read(file: File, expectedOwner: String? = null): Account? = runCatching {
        require(file.canonicalFile.parentFile==file.parentFile?.canonicalFile && file.length() in 1..4194304)
        val bytes=file.readBytes()
        val crc=java.util.zip.CRC32().apply { update(bytes) }.value
        val cached=last?.takeIf { it.path==file.path && it.size==bytes.size && it.crc==crc }
        val account=if (cached!=null) cached.account else parse(String(bytes,Charsets.ISO_8859_1)).also { last=Parsed(file.path,bytes.size,crc,it) }
        account?.takeIf { expectedOwner==null || it.owner==expectedOwner }
    }.getOrNull()
    private fun parse(text: String): Account? = runCatching {
        val literal=StatusMarginRepair.literalTable(text,"bookorbit") ?: return null
        val raw=StatusMarginRepair.stringFields(literal,setOf("server_url","username","userkey")) ?: return null
        fun value(key: String)=LuaValue.utf8(raw[key] as? String ?: error("missing")).also { require(it.isNotEmpty() && it.length<=4096) }
        val server=CoverProtocol.apiBase(value("server_url")) ?: return null
        val user=value("username"); val key=value("userkey")
        require(server.startsWith("https://") || server.startsWith("http://"))
        val owner=LuaValue.str(user)+"|"+LuaValue.str(server.lowercase(java.util.Locale.ROOT))
        Account(owner,CacheWorker.Creds(server,user,key))
    }.getOrNull()
}
