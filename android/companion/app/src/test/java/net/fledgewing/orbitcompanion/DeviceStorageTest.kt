package net.fledgewing.orbitcompanion

import net.fledgewing.orbitcompanion.server.bookorbit.CacheStore
import java.io.File
import java.nio.file.Files
import org.junit.Assert.*
import org.junit.Test

class DeviceStorageTest {
    private fun fixture(run: (File,CacheStore,MutableList<LocalBook>,DeviceStorage)->Unit) {
        val volume=Files.createTempDirectory("storage-fixture").toFile()
        val root=File(volume,"koreader/settings/orbit-cache").apply { mkdirs() }
        val files=mutableListOf<LocalBook>()
        val adapter=object: ServerAdapter {
            override val id="fixture"
            override fun localFiles(owner: String)=files
        }
        CacheStore(root,{}, { JdbcSql(it) }).use { store ->
            store.setMeta("owner","fixture")
            val storage=DeviceStorage(store,adapter,volume,File(volume,"covers"),{32_000_000_000L to 1_200_000_000L},{1_800_000_000L},{ it.md5?.toLongOrNull() })
            try { run(volume,store,files,storage) } finally { volume.deleteRecursively() }
        }
    }
    private fun book(volume: File,name: String,size: Int)=File(volume,"Books/$name.epub").apply { requireNotNull(parentFile).mkdirs(); writeBytes(ByteArray(size)) }
    private fun actions(data: Map<String,Any?>)=(data["actions"] as List<*>).map { it as Map<*,*> }
    @Test fun storageSummaryPublishesFriendlyFolderAndZeroWhenFilesAreNotIndexed()=fixture { volume,store,_,storage ->
        assertEquals("Internal storage · Books folder",LuaValue.utf8(storage.summary("fixture")["folder_display"] as String))
        assertEquals("Internal storage · Main folder",LuaValue.utf8(storage.summary("fixture",currentFolder=volume.path)["folder_display"] as String))
        val unavailable=DeviceStorage(store,object:ServerAdapter { override val id="fixture" },volume,File(volume,"covers"),{32L to 16L})
        assertEquals(0,unavailable.summary("fixture")["on_device"])
    }

    @Test fun realFilesCapacityAndSmallSnapshot()=fixture { volume,_,files,storage ->
        files+=LocalBook(book(volume,"old",100),false,"1")
        files+=LocalBook(book(volume,"done",200),true,null)
        File(volume,"covers").mkdirs(); File(volume,"covers/1.jpg").writeBytes(ByteArray(70))
        val data=storage.summary("fixture")
        assertEquals(1_200_000_000L,data["free"]); assertEquals(32_000_000_000L,data["total"])
        assertEquals(2,data["on_device"]); assertTrue((data["warning"] as String).contains("Downloads still work"))
        val parts=data["parts"] as List<*>; assertEquals(300L,(parts[0] as Map<*,*>)["bytes"])
        assertEquals(listOf("old","finished","covers"),actions(data).map { it["id"] })
        assertTrue(LuaValue.encode(data).size<16384)
    }
    @Test fun removalKeepsSidecarsProgressAndServerCatalog()=fixture { volume,store,files,storage ->
        val file=book(volume,"done",200); files+=LocalBook(file,true,null)
        val sidecar=File(requireNotNull(file.parentFile),"done.sdr/metadata.epub.lua").apply { requireNotNull(parentFile).mkdirs(); writeText("progress") }
        val action=actions(storage.summary("fixture")).single()
        val result=storage.command("fixture","storage.free",mapOf("action" to "finished","token" to action["token"]))
        assertFalse(file.exists()); assertEquals("progress",sidecar.readText()); assertEquals("fixture",store.meta("owner"))
        assertTrue(actions(result).isEmpty()); assertEquals(0,result["on_device"])
    }
    @Test fun individualRemovalRequiresExactPreviewAndKeepsSidecarAndOtherBooks()=fixture { volume,_,files,storage ->
        val a=book(volume,"one",100);val b=book(volume,"two",200)
        files+=LocalBook(a,false,null);files+=LocalBook(b,false,null)
        val sidecar=File(a.parentFile,"one.sdr/metadata.epub.lua").apply { parentFile!!.mkdirs();writeText("saved annotations") }
        val preview=storage.removal("fixture",mapOf("path" to a.path))
        assertEquals(1,preview["row_count"]);assertTrue(LuaValue.encode(preview).size<=16384)
        val result=storage.command("fixture","storage.remove",mapOf("path" to a.path,"token" to preview["token"]))
        assertEquals(true,result["ok"]);assertFalse(a.exists());assertTrue(b.exists())
        assertEquals("saved annotations",sidecar.readText())
    }
    @Test fun individualRemovalRefusesChangedIdentityMissingConfirmationAndOpenBook()=fixture { volume,_,files,storage ->
        val a=book(volume,"one",100);files+=LocalBook(a,false,null)
        val preview=storage.removal("fixture",mapOf("path" to a.path))
        assertEquals("changed",storage.command("fixture","storage.remove",mapOf("path" to a.path))["error"])
        a.appendText("new revision")
        assertEquals("changed",storage.command("fixture","storage.remove",mapOf("path" to a.path,"token" to preview["token"]))["error"])
        assertThrows(IllegalArgumentException::class.java) { storage.removal("fixture",mapOf("path" to a.path,"exclude_path" to a.path)) }
        assertTrue(a.exists())
    }
    @Test fun individualRemovalRejectsWrongOwnerUntrackedFileAndSymlink()=fixture { volume,_,files,storage ->
        val a=book(volume,"one",100)
        assertThrows(IllegalArgumentException::class.java) { storage.removal("fixture",mapOf("path" to a.path)) }
        files+=LocalBook(a,false,null)
        assertThrows(IllegalArgumentException::class.java) { storage.removal("other",mapOf("path" to a.path)) }
        val link=File(a.parentFile,"alias.epub");Files.createSymbolicLink(link.toPath(),a.toPath())
        assertThrows(IllegalArgumentException::class.java) { storage.removal("fixture",mapOf("path" to link.path)) }
        assertTrue(a.exists())
    }
    @Test fun newlyEligibleOrReplacedFilesRequireNewConfirmation()=fixture { volume,_,files,storage ->
        val file=book(volume,"done",200); files+=LocalBook(file,true,null)
        val action=actions(storage.summary("fixture")).single()
        file.appendText("replacement")
        val result=storage.command("fixture","storage.free",mapOf("action" to "finished","token" to action["token"]))
        assertTrue((result["error"] as String).contains("Files changed"))
        assertTrue(file.exists())
    }
    @Test fun unknownLastOpenIsNotSixMonthsOldAndSymlinksCannotEscape()=fixture { volume,_,files,storage ->
        val file=book(volume,"unknown",100); files+=LocalBook(file,false,null)
        val outside=Files.createTempFile("storage-outside",".epub").toFile().apply { writeText("outside") }
        try {
            val link=File(volume,"Books/escape.epub"); Files.createSymbolicLink(link.toPath(),outside.toPath())
            files+=LocalBook(link,true,"1")
            val data=storage.summary("fixture")
            assertEquals(1,data["on_device"]); assertTrue(actions(data).isEmpty()); assertTrue(outside.exists())
        } finally { outside.delete() }
    }
    @Test fun missingCapacityNeverFabricatesBarOrCapacity()=fixture { volume,store,_,_ ->
        val storage=DeviceStorage(store,object:ServerAdapter { override val id="other" },volume,File(volume,"covers"),{ error("unavailable") })
        val data=storage.summary("fixture")
        assertEquals(false,data["available"]); assertNull(data["free"]); assertNull(data["total"])
        assertEquals(0,data["on_device"]); assertTrue((data["parts"] as List<*>).isEmpty())
    }
    @Test fun foldersArePersistedAndValidatedByTheWorker()=fixture { volume,_,_,storage ->
        val result=storage.command("fixture","storage.folder",mapOf("folder" to "BookSync"))
        assertEquals("BookSync",storage.summary("fixture")["folder"])
        assertEquals(File(volume,"BookSync").canonicalPath,LuaValue.utf8(result["download_path"] as String))
        assertTrue(File(volume,"BookSync").isDirectory)
        assertThrows(IllegalArgumentException::class.java) { storage.command("fixture","storage.folder",mapOf("folder" to "../escape")) }
        assertThrows(IllegalArgumentException::class.java) { storage.command("other","storage.folder",mapOf("folder" to "Books")) }
    }
    @Test fun folderChangePublishesOnlyAfterPreparationAndRetainsOldChoiceOnFailure()=fixture { volume,store,files,_ ->
        val target=File(store.root,"download-folder").apply { writeText("Books") }
        files+=LocalBook(book(volume,"kept",200),false,null)
        var preparing=false
        var fail=false
        val adapter=object:ServerAdapter {
            override val id="fixture"
            override fun localFiles(owner:String):List<LocalBook> {
                if(preparing) {
                    assertEquals("Books",target.readText())
                    assertEquals(File(volume,"Books"),DeviceStorage.downloadRoot(store.root))
                    if(fail) error("scan failed")
                }
                return files
            }
        }
        val storage=DeviceStorage(store,adapter,volume,File(volume,"covers"),{32_000_000_000L to 4_000_000_000L})
        preparing=true;fail=true
        assertThrows(IllegalStateException::class.java) { storage.command("fixture","storage.folder",mapOf("folder" to "BookSync")) }
        assertEquals("Books",target.readText())
        fail=false
        val result=storage.command("fixture","storage.folder",mapOf("folder" to "BookSync"))
        preparing=false
        assertEquals("BookSync",target.readText());assertEquals("/BookSync",result["folder_label"])
        assertEquals(1,result["on_device"]);assertTrue(files.single().file.exists())
        assertEquals("/BookSync",storage.summary("fixture",currentFolder=File(volume,"Books").path)["folder_label"])
    }
    @Test fun folderChangeRetainsLibraryWindowsAndAtomicallyUpdatesStorageRows()=fixture { volume,store,_,_ ->
        var reads=0
        val adapter=object:ServerAdapter {
            override val id="fixture"
            override fun localFiles(owner:String)=emptyList<LocalBook>()
            override fun project(owner:String,request:Map<*,*>):Map<String,Any?> {
                reads++
                return mapOf("total" to 59,"items" to emptyList<Any>(),"freshness" to mapOf("saved" to true))
            }
        }
        fun request(op:String)=String(LuaValue.encode(mapOf("op" to op,"limit" to 1,"current_folder" to File(volume,"Books").path)),Charsets.ISO_8859_1)
        fun stored(op:String)=store.db().query("SELECT body FROM library_views WHERE owner=? AND request=?","fixture",request(op)) { it.bytes(0)!! }.single()
        val model=LibraryReadModel(store,log={},adapter=adapter)
        model.publish("fixture",listOf(request("window"),request("counts"),request("storage.summary")))
        val page=stored("window");val count=stored("counts");val before=reads
        model.storageCommand("fixture","storage.folder",mapOf("folder" to "BookSync"))
        assertEquals(before,reads);assertArrayEquals(page,stored("window"));assertArrayEquals(count,stored("counts"))
        val summary=LuaValue.parse(stored("storage.summary")) as Map<*,*>
        assertEquals("BookSync",summary["folder"]);assertEquals("/BookSync",summary["folder_label"])
    }
    @Test fun normalCapacityHasNoWarningAndForegroundBookIsProtected()=fixture { volume,store,files,storage ->
        val file=book(volume,"open",100); files+=LocalBook(file,true,"1")
        val preview=storage.summary("fixture",file.path)
        assertTrue(actions(preview).isEmpty()); assertEquals(1,preview["on_device"])
        val adapter=object:ServerAdapter { override val id="fixture"; override fun localFiles(owner:String)=files }
        val normal=DeviceStorage(store,adapter,volume,File(volume,"covers"),{32_000_000_000L to 4_200_000_000L})
        assertNull(normal.summary("fixture")["warning"])
        assertEquals(32_000_000_000L,normal.summary("fixture")["total"])
    }

    @Test fun existingFolderIsDisplayedWithoutSilentlyChangingIt()=fixture { volume,_,_,storage ->
        val current=File(volume,"Existing books").apply { mkdirs() }
        val data=storage.summary("fixture",currentFolder=current.path)
        assertEquals("/Existing books",LuaValue.utf8(data["folder_label"] as String))
        assertEquals("current",data["folder"])
        assertEquals("current",((data["folders"] as List<*>).first() as Map<*,*>)["id"])
        assertEquals(current.canonicalPath,LuaValue.utf8(data["download_path"] as String))
        assertEquals("/Books",storage.summary("fixture")["folder_label"])
    }

    @Test fun clearCoversIncludesOwnedAccountSubfolders()=fixture { volume,_,_,storage ->
        val cover=File(volume,"covers/account-cache/1.jpg").apply { requireNotNull(parentFile).mkdirs(); writeBytes(ByteArray(100)) }
        val marker=File(cover.parentFile,".thumbnails/1.jpg.done").apply { requireNotNull(parentFile).mkdirs(); writeText("sized") }
        val action=actions(storage.summary("fixture")).single()
        assertEquals("covers",action["id"]); assertEquals(105L,action["bytes"])
        storage.command("fixture","storage.free",mapOf("action" to "covers","token" to action["token"]))
        assertFalse(cover.exists()); assertFalse(marker.exists()); assertTrue(actions(storage.summary("fixture")).isEmpty())
    }

    @Test fun shallowProjectionRootsStillPublishUnavailableCapacity() {
        val store=object:ProjectionStore {
            override val root=File("/storage-fixture")
            override fun db():Sql=error("not used")
            override fun meta(k:String):String?=null
            override fun <T> transaction(block:()->T):T=block()
            override fun close() {}
        }
        val data=DeviceStorage(store,object:ServerAdapter { override val id="fixture" }).summary("fixture")
        assertEquals(false,data["available"]); assertNull(data["total"])
        assertEquals(store.root,DeviceStorage.downloadRoot(store.root).parentFile)
    }

    @Test fun removalRefreshesFileJoinsAndCoverReferencesButKeepsBatterySnapshots()=fixture { volume,store,files,storage ->
        val file=book(volume,"done",200); files+=LocalBook(file,true,null)
        var level=78
        val adapter=object:ServerAdapter {
            override val id="fixture"
            override fun localFiles(owner:String)=files
            override fun project(owner:String,request:Map<*,*>)=mapOf<String,Any?>("items" to listOf(mapOf(
                "key" to "fixture-book", "local_path" to file.takeIf { it.isFile }?.path?.let(LuaValue::str))),"freshness" to mapOf("saved" to true))
        }
        val model=LibraryReadModel(store,log={},adapter=adapter,battery={mapOf("level" to level)})
        val operations=listOf("window","book","reader","reader.finish","cover","cover.reference","groups","series","counts","facets","sources","battery")
        fun request(op:String)=String(LuaValue.encode(mapOf("op" to op,"limit" to 1)),Charsets.ISO_8859_1)
        fun result(op:String)=LuaValue.parse(store.db().query("SELECT body FROM library_views WHERE owner=? AND request=?","fixture",request(op)) { it.bytes(0)!! }.single()) as Map<*,*>
        model.publish("fixture",operations.map(::request))
        assertNotNull((((result("groups")["items"] as List<*>).single()) as Map<*,*>)["local_path"])
        val action=actions(storage.summary("fixture")).single()
        level=0
        model.storageCommand("fixture","storage.free",mapOf("action" to "finished","token" to action["token"]))
        for(op in operations.filter { it!="battery" }) assertNull(op,(((result(op)["items"] as List<*>).single()) as Map<*,*>)["local_path"])
        assertEquals(78L,result("battery")["level"])
    }

}
