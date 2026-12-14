// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files

// @fixture upgrade-0.11.4/settings.reader.lua
class NativeUpgradeRecoveryTest {
    private class Vault:AccountVault {
        var value:Map<String,Any?>?=mapOf("legacyImported" to true)
        var fail=false
        override fun load()=value
        override fun save(value:Map<String,Any?>?) { if(fail) error("synthetic checkpoint failure");this.value=value }
    }
    private fun fixture(block:(ServerCredentials,Vault,File,LifecycleQueue,String,String,String)->Unit) {
        val root=Files.createTempDirectory("preview-recovery").toFile()
        try {
            File("../../../shared/fixtures/upgrade-0.11.4/settings.reader.lua").copyTo(File(root,"settings.reader.lua"))
            val settings=File(root,"settings").also { it.mkdirs() }
            val native=LegacyCoverSource.read(File(root,"settings.reader.lua"))!!
            val vault=Vault();val credentials=ServerCredentials(vault)
            credentials.set("sync",ServerCredentials.Login(native.credentials.server,native.credentials.user,native.credentials.key,"user"))
            val previous=credentials.login("sync")!!.owner()
            JdbcSql(File(root,"journal.db")).use { sql ->
                val queue=LifecycleQueue(sql)
                val document="b".repeat(32)
                val job=queue.enqueue("bookorbit",previous,document,LuaValue.encode(mapOf("percentage" to .5)),setOf("match","stats"),LuaValue.encode(mapOf("remote_pending" to mapOf("annotations" to true))))
                queue.record("bookorbit",previous,document,mapOf("path" to "/synthetic/book.epub","pending" to true,"token" to "kept-consent"))
                block(credentials,vault,settings,queue,previous,native.owner,job)
            }
        } finally { root.deleteRecursively() }
    }
    private fun adapter(c:ServerCredentials,settings:File,owner:String):BookOrbitServerAdapter {
        val account=BookOrbitAccount(c.accountVault,object:BookOrbitAccount.Http {
            override fun request(server:String,path:String,method:String,body:Map<String,Any?>?,bearer:String?):BookOrbitAccount.Reply = error("recovery must be offline")
        })
        return BookOrbitServerAdapter(c,account,object:BookOrbitServerAdapter.ConnectorTransport {
            override fun request(server:String,path:String,method:String,body:Map<String,Any?>?,headers:Map<String,String>):BookOrbitAccount.Reply = error("recovery must be offline")
            override fun download(server:String,path:String,headers:Map<String,String>,destination:File):Boolean = error("recovery must be offline")
        },legacyAccount={LegacyCoverSource.read(File(settings.parentFile,"settings.reader.lua"))}).also { it.cachedCatalogOwner={owner} }
    }
    @Test fun rescuedPreviewLoginRejoinsItsRetainedCatalogWithoutLosingAnySyncPhase() = fixture { c,_,settings,q,previous,native,job ->
        adapter(c,settings,native).importLifecycle(q,settings,true)
        assertEquals(native,c.login("sync")!!.owner())
        assertTrue(c.login("sync")!!.adopted)
        val entry=q.window("bookorbit",native).single()
        assertEquals(job,entry.id);assertEquals(setOf("match","stats"),entry.acknowledged)
        assertEquals(true,((LuaValue.parse(entry.checkpoint) as Map<*,*>)["remote_pending"] as Map<*,*>)["annotations"])
        assertEquals("kept-consent",q.record("bookorbit",native,entry.document)["token"])
        assertEquals(0,q.window("bookorbit",previous).size)
    }
    @Test fun crashBetweenJournalAndVaultCheckpointRetriesWithoutDroppingIntent() = fixture { c,v,settings,q,previous,native,job ->
        v.fail=true
        assertThrows(IllegalStateException::class.java) { adapter(c,settings,native).importLifecycle(q,settings,true) }
        assertEquals(previous,c.login("sync")!!.owner())
        assertEquals(job,q.window("bookorbit",native).single().id)
        v.fail=false
        val restarted=ServerCredentials(v)
        adapter(restarted,settings,native).importLifecycle(q,settings,true)
        assertEquals(native,restarted.login("sync")!!.owner())
        assertEquals(job,q.window("bookorbit",native).single().id)
    }
    @Test fun conflictingDecisionsNeverGetMergedOrOverwritten() = fixture { c,_,settings,q,previous,native,job ->
        val document=q.window("bookorbit",previous).single().document
        q.record("bookorbit",native,document,mapOf("token" to "independent-consent"))
        adapter(c,settings,native).importLifecycle(q,settings,true)
        assertEquals(previous,c.login("sync")!!.owner())
        assertEquals(job,q.window("bookorbit",previous).single().id)
        assertEquals("independent-consent",q.record("bookorbit",native,document)["token"])
    }
}
