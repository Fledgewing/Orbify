// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.zip.GZIPInputStream

// @fixture upgrade-0.11.4/opds.lua @fixture upgrade-0.11.4/settings.reader.lua @fixture upgrade-0.11.4/orbit.db.gz @fixture upgrade-0.11.4/orbit-legacy.db.gz
/** Synthetic database produced by the v0.11.4-rc.4 companion, not the current schema writer. */
class NativeUpgradeTest {
    @Test fun taggedBulkCatalogCanBeSearchedOfflineWithItsAdoptedLogin() = upgrade("orbit.db.gz",true)
    @Test fun taggedPageCatalogCanBeSearchedOfflineWithItsAdoptedLogin() = upgrade("orbit-legacy.db.gz",false)
    private fun upgrade(database: String, bulk: Boolean) {
        val root=Files.createTempDirectory("native-catalog-upgrade").toFile()
        try {
            val fixtures=File("../../../shared/fixtures/upgrade-0.11.4")
            val settings=File(root,"settings.reader.lua");File(fixtures,settings.name).copyTo(settings)
            val opds=File(root,"opds.lua");File(fixtures,opds.name).copyTo(opds)
            val credentials=ServerCredentials(object:AccountVault {
                var data:Map<String,Any?>?=null
                override fun load()=data
                override fun save(value:Map<String,Any?>?) { data=value }
            })
            LegacyLoginAdoption.run(credentials,settings,opds)
            val owner=credentials.login("sync")!!.owner()
            GZIPInputStream(File(fixtures,database).inputStream()).use { input -> File(root,"orbit.db").outputStream().use { input.copyTo(it) } }
            CacheStore(root,{},::JdbcSql).use { store ->
                assertEquals(owner,store.meta("owner"))
                assertEquals(10020L,store.db().query("SELECT count(*) FROM ${if(bulk) "bulk_books" else "books"}") { it.long(0) }.single())
                val request=LuaValue.encode(mapOf("op" to "window","source" to "search","query" to mapOf("q" to "Synthetic book 10020","sort" to "match"),"limit" to 23,"bytes" to 15000)).toString(Charsets.ISO_8859_1)
                LibraryReadModel(store,log={},readingStats={ emptyMap() },changedEvent={}).publish(owner,listOf(request))
                val result=store.db().query("SELECT body FROM library_views WHERE owner=? AND request=?",owner,request) { LuaValue.parse(it.bytes(0)!!) as Map<*,*> }.single()
                assertEquals(1L,result["total"])
                assertEquals("Synthetic book 10020",((result["items"] as List<*>).single() as Map<*,*>)["title"])
                assertEquals(if(bulk) "1" else null,store.meta("bulk_active"))
            }
        } finally { root.deleteRecursively() }
    }
}
