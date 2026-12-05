package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files

class LibraryTest {
    @Test fun personalCatalogReadsWholeSavedGenerationButPublishesOneBook() {
        store().use { st ->
            seed(st)
            for (i in 6L..40L) st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",i,
                LuaValue.encode(mapOf("id" to i,"title" to "Book $i","readStatus" to "unread")))
            val catalog=BookOrbitProjection(st).personalCatalog(owner)
            assertEquals(40,(catalog["items"] as List<*>).size)
            assertEquals(24,(read(st,mapOf("op" to "window","source" to "all","limit" to 24))["items"] as List<*>).size)
            for(kind in listOf("recommended","discover")) {
                val result=read(st,mapOf("op" to "personal.reading","kind" to kind,"limit" to 1))
                assertEquals("ready",result["state"]); assertEquals(1L,result["row_count"])
                assertTrue(LuaValue.encode(result).size<=16384)
                assertEquals("unread",(result["book"] as Map<*,*>)["status"])
                assertNull(result["items"])
            }
            assertEquals("unauthorized",BookOrbitProjection(st).personalCatalog("other")["error"])
        }
    }

    @Test fun localStoragePublishesOneSmallRowWithoutInventingCapacity() {
        store().use { st ->
            val request=String(LuaValue.encode(mapOf("op" to "storage.summary","limit" to 1,"bytes" to 16384)),Charsets.ISO_8859_1)
            LibraryReadModel(st,log={}).publish(owner,listOf(request))
            val body=st.db().query("SELECT body FROM library_views WHERE request=?",request) { it.bytes(0)!! }.single()
            val data=LuaValue.parse(body) as Map<*,*>
            assertTrue(body.size<=16384)
            assertNull(data["total"]); assertNull(data["free"])
            assertEquals(false,data["available"])
        }
    }
    @Test fun collectionsUseBoundedOpaquePagesAndCachedMembership() {
        store().use { st ->
            seed(st)
            for(i in 1..8) st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'collections',?,?,?,?)",i,i.toString(),"Collection $i",i)
            val page=read(st,mapOf("op" to "collections","limit" to 6))
            assertEquals(6,(page["items"] as List<*>).size); assertEquals(6L,page["next"])
            val next=read(st,mapOf("op" to "collections","limit" to 6,"offset" to 6))
            assertEquals(2,(next["items"] as List<*>).size); assertNull(next["next"])
            st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,'collectionId','1',3,?)",LuaValue.encode(emptyMap<String,Any>()))
            val source=mapOf("kind" to "collection","key" to BookOrbitLibrary.key(owner,"collection",1))
            val books=read(st,mapOf("op" to "window","source" to source))["items"] as List<*>
            assertEquals(listOf("Book 3"),books.map { (it as Map<*,*>)["title"] })
            st.setMeta("bulk_complete",null)
            assertEquals("Not saved yet",read(st,mapOf("op" to "collections"))["empty"])
            assertEquals("Not saved yet",read(st,mapOf("op" to "window","source" to source))["empty"])
        }
    }
    @Test fun namedLibraryAndCollectionShortcutsPageOpaqueAccountScopedMembership() {
        store().use { st ->
            seed(st)
            for((section,kind) in listOf("libraries" to "library","collections" to "collection")) {
                for(i in 1..8) st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,?,?,?,?,?)",section,i,i.toString(),"Source $i",i)
                st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,?,'7',3,?)",if(kind=="library") "libraryId" else "collectionId",LuaValue.encode(emptyMap<String,Any>()))
                val first=read(st,mapOf("op" to "sources","category" to section,"limit" to 6))
                assertEquals(6,(first["items"] as List<*>).size);assertEquals(8L,(first["total"] as Number).toLong())
                val next=read(st,mapOf("op" to "sources","category" to section,"offset" to 6,"limit" to 6))
                val row=(next["items"] as List<*>).first() as Map<*,*>
                assertEquals("$kind:${BookOrbitLibrary.key(owner,kind,7)}",row["src"])
                val books=read(st,mapOf("op" to "window","source" to mapOf("kind" to kind,"key" to BookOrbitLibrary.key(owner,kind,7))))["items"] as List<*>
                assertEquals(listOf("Book 3"),books.map { (it as Map<*,*>)["title"] })
                assertEquals("missing",read(st,mapOf("op" to "window","source" to mapOf("kind" to kind,"key" to BookOrbitLibrary.key("other",kind,7))))["error"])
            }
            assertTrue((read(st,mapOf("op" to "sources","category" to "collections","allow_collections" to false))["items"] as List<*>).isEmpty())
            st.setMeta("bulk_complete",null)
            assertEquals(false,(read(st,mapOf("op" to "sources","category" to "libraries"))["freshness"] as Map<*,*>)["saved"])
        }
    }
    @Test fun libraryRootCountsSeparateIncompleteIndexesFromKnownZero() {
        store().use { st ->
            seed(st)
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'libraries',1,'7','Shelf',5)")
            val summary=read(st,mapOf("op" to "library.summary"));val browse=summary["browse"] as Map<*,*>
            assertEquals(1L,browse["libraries"]);assertEquals(0L,browse["collections"])
            assertEquals(0L,summary["on_device"]);assertNotNull(summary["in_progress"]);assertTrue(LuaValue.encode(summary).size<16384)
            st.setMeta("bulk_complete",null)
            val incomplete=read(st,mapOf("op" to "library.summary"))["browse"] as Map<*,*>
            assertNull(incomplete["libraries"]);assertNull(incomplete["collections"])
        }
    }
    @Test fun pickBackUpUsesOldestInProgressExcludesHeroBeforeFilteringAndPreservesCounts() {
        store().use { st ->
            seed(st)
            for((id,date) in listOf(1L to "2026-11-27",2L to "2026-09-01",3L to "2026-01-01")) st.db().exec("UPDATE bulk_books SET item=? WHERE g=1 AND id=?",LuaValue.encode(mapOf("id" to id,"title" to "Book $id","readStatus" to if(id==2L) "rereading" else "reading","lastReadAt" to date)),id)
            fun window(extra:Map<String,Any?> = emptyMap()):Map<*,*> = read(st,mapOf("op" to "window","source" to "pick-back-up","limit" to 6)+extra)
            val page=window();assertEquals(2L,(page["total"] as Number).toLong())
            assertEquals(listOf("Book 3","Book 2"),(page["items"] as List<*>).map { (it as Map<*,*>)["title"] })
            assertEquals(listOf("Book 2"),(window(mapOf("query" to mapOf("q" to "Book 2")))["items"] as List<*>).map { (it as Map<*,*>)["title"] })
            for(i in 6L..7L) st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",i,LuaValue.encode(mapOf("id" to i,"title" to "Book $i","readStatus" to "reading","lastReadAt" to if(i==7L) "" else null)))
            val datedThenUnknown=window()["items"] as List<*>
            assertEquals(listOf("Book 3","Book 2","Book 6","Book 7"),datedThenUnknown.map { (it as Map<*,*>)["title"] })
            assertEquals("Last read unknown",(datedThenUnknown[2] as Map<*,*>)["status_note"])
            val sources=read(st,mapOf("op" to "sources","category" to "builtin","offset" to 6,"limit" to 6))
            val choice=(sources["items"] as List<*>).map { it as Map<*,*> }.first { it["src"]=="pickup" }
            assertEquals("pickup",choice["src"]);assertEquals(4L,(choice["count"] as Number).toLong());assertEquals(0L,(choice["default_sort"] as Number).toLong())
            // Even with every date unknown, exclusion must match Reading now's hero.
            for(i in 1L..3L) st.db().exec("UPDATE bulk_books SET item=? WHERE g=1 AND id=?",LuaValue.encode(mapOf("id" to i,"title" to "Book $i","readStatus" to "reading")),i)
            val hero=((read(st,mapOf("op" to "window","source" to "reading","limit" to 1))["items"] as List<*>).first() as Map<*,*>)["key"]
            assertFalse((window()["items"] as List<*>).any { (it as Map<*,*>)["key"]==hero })
        }
    }
    private val owner = "fixture|https://library.invalid"
    private val book = mapOf<String, Any?>("key" to "b", "title" to "The Moon", "authors" to listOf("A", "B"), "series" to listOf("Orbit"),
        "tags" to listOf("Space"), "status" to "reading", "want_to_read" to true, "on_device" to true,
        "pages" to 200, "rating" to 4, "added" to "2026-11-01", "rank" to 0, "last_read" to "2026-11-03")

    @Test fun connectorSelectionGroupingKeepsTheOriginalSubsetAndBoundsNestedRows() {
        store().use { st ->
            seed(st)
            // The same saved query windows used by the native list, not a Lua-held catalog.
            for(i in 1L..5L) st.putItem(mapOf("id" to i,"title" to "Book $i","authors" to listOf(if(i<4) "A" else "B")),100)
            val source=mapOf("kind" to "selection","selection" to mapOf("ids" to "2,4"))
            val result=read(st,mapOf("op" to "groups","source" to source,"query" to mapOf("group" to "author"),"limit" to 8))
            assertEquals(2L,(result["total"] as Number).toLong())
            assertTrue(LuaValue.encode(result).size<=16384)
            assertTrue((result["row_count"] as Number).toInt()<=8)
            val text=result.toString();assertTrue(text.contains("Book 2"));assertTrue(text.contains("Book 4"));assertFalse(text.contains("Book 1"))
        }
    }
    @Test fun nestedRowsCannotUnderreportTheInheritedCallerBudget() {
        store().use { st ->
            val adapter=object : ServerAdapter {
                override val id="fixture"
                override fun project(owner: String, request: Map<*,*>): Map<String,Any?> = mapOf(
                    "items" to listOf(mapOf("books" to List(24) { mapOf("key" to "$it") })),"row_count" to 1)
            }
            val request=String(LuaValue.encode(mapOf("op" to "groups","limit" to 24)),Charsets.ISO_8859_1)
            LibraryReadModel(st,{99},{},adapter=adapter).publish(owner,listOf(request))
            val result=st.db().query("SELECT body FROM library_views WHERE request=?",request) { LuaValue.parse(it.bytes(0)!!) as Map<*,*> }.single()
            assertEquals("budget",result["error"])
        }
    }
    @Test fun seriesUsesCompletePrimaryAndSecondaryMembershipAndNeverLeaksOrExceedsBudget() {
        store().use { st ->
            seed(st)
            val key=BookOrbitLibrary.key(owner,"series",9)
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'series',0,'series:9','Orbit',5)")
            for (i in 1..5) st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,'seriesId','9',?,?)",i,
                LuaValue.encode(mapOf("seriesId" to 9,"seriesName" to "Orbit","seriesIndex" to 6-i)))
            val args=mapOf("op" to "series","key" to key,"limit" to 8)
            val series=read(st,args)
            assertEquals(5L,series["total"])
            assertEquals(listOf(1L,2L,3L,4L),(series["items"] as List<*>).map { (it as Map<*,*>)["number"] })
            assertEquals("Orbit",series["title"])
            assertTrue((series["row_count"] as Number).toInt()<=8)
            assertTrue(LuaValue.encode(series).size<=16384)
            assertFalse(series.toString().contains("seriesIndex"))
            assertEquals("missing",read(st,args+("key" to BookOrbitLibrary.key("another-owner","series",9)))["error"])
            assertEquals("budget",read(st,args+("bytes" to 256))["error"])
            st.setMeta("bulk_complete",null)
            assertEquals(false,(read(st,args)["freshness"] as Map<*,*>)["saved"])
            assertTrue((read(st,args)["items"] as List<*>).isEmpty())
        }
    }
    @Test fun groupedWindowsApplySearchBeforeGroupingAndChargeNestedBooksToCaller() {
        store().use { st ->
            seed(st)
            val args=mapOf("op" to "groups","source" to "search","query" to mapOf("q" to "Book","group" to "series"),"limit" to 8)
            val groups=read(st,args)
            val row=(groups["items"] as List<*>).single() as Map<*,*>
            assertEquals("Not in a series",row["title"]); assertEquals("All 5",row["count_text"])
            assertEquals(4L,groups["row_count"])
            assertEquals(3,(row["books"] as List<*>).size)
            assertEquals("budget",read(st,args+("limit" to 1))["error"])
            assertEquals(1L,read(st,args+("query" to mapOf("q" to "Book 1","group" to "author")))["total"])
        }
    }
    @Test fun batteryIsOneBoundedLocalProjectionWithoutACatalog() {
        store().use { st ->
            val logs=mutableListOf<String>()
            val request=String(LuaValue.encode(mapOf("op" to "battery","limit" to 1,"bytes" to 16384)),Charsets.ISO_8859_1)
            LibraryReadModel(st,{99},logs::add, battery={ mapOf("level" to 78,"freshness" to mapOf("origin" to "local-device")) }).publish(owner,listOf(request))
            val body=st.db().query("SELECT body FROM library_views WHERE request=?",request) { it.bytes(0)!! }.single()
            assertEquals(78L,(LuaValue.parse(body) as Map<*,*>)["level"])
            assertTrue(body.size<=16384); assertEquals(1,logs.size)
            val tiny=String(LuaValue.encode(mapOf("op" to "battery","bytes" to 256)),Charsets.ISO_8859_1)
            LibraryReadModel(st,{99},{},battery={ mapOf("oversized" to "x".repeat(16385)) }).publish(owner,listOf(tiny))
            assertEquals("budget",(LuaValue.parse(st.db().query("SELECT body FROM library_views WHERE request=?",tiny) { it.bytes(0)!! }.single()) as Map<*,*>)["error"])
        }
    }
    @Test fun batteryReadingStatsAndClockShareTheExistingBatch() {
        store().use { st ->
            val requests=listOf("battery","reading.stats","device.clock").map { op -> String(LuaValue.encode(mapOf("op" to op,"limit" to 1)),Charsets.ISO_8859_1) }
            LibraryReadModel(st,{99},{},readingStats={ mapOf("hours" to listOf(1,2)) },battery={ mapOf("level" to 78) }).publish(owner,requests)
            val results=st.db().query("SELECT body FROM library_views") { LuaValue.parse(it.bytes(0)!!) as Map<*,*> }
            assertEquals(3,results.size)
            assertTrue(results.any { it["state"] == "ready" && it["time"] is String })
            assertTrue(results.any { it["level"] == 78L }); assertTrue(results.any { it["hours"] == listOf(1L,2L) })
        }
    }
    @Test fun settingsModeEstimatesUseTheMeasuredBatteryProvider() {
        store().use { st ->
            val request=String(LuaValue.encode(mapOf("op" to "mode-estimates","limit" to 1)),Charsets.ISO_8859_1)
            LibraryReadModel(st,{99},{},battery={ mapOf("modes" to listOf(mapOf(
                "id" to "battery-saver", "hours_usual_use" to 48.0, "estimated" to false))) }).publish(owner,listOf(request))
            val result=st.db().query("SELECT body FROM library_views WHERE request=?",request) { LuaValue.parse(it.bytes(0)!!) as Map<*,*> }.single()
            val item=(result["items"] as List<*>).single() as Map<*,*>
            assertEquals("saver",item["id"])
            assertEquals(true,item["measured"])
            assertEquals(48L,(item["hours_usual_use"] as Number).toLong())
            assertTrue(LuaValue.utf8(item["text"] as String).contains("at your usual use"))
        }
    }
    @Test fun settingsModeEstimatesInheritCallerRowsAndNeverInventNewDeviceHours() {
        store().use { st ->
            val rows=read(st,mapOf("op" to "mode-estimates","limit" to 3))["items"] as List<*>
            assertEquals(3,rows.size)
            assertTrue(rows.all { val r=it as Map<*,*>; r["measured"]==false && r["hours_usual_use"]==null })
            assertEquals(1,(read(st,mapOf("op" to "mode-estimates","limit" to 1))["items"] as List<*>).size)
        }
    }
    @Test fun everyNeutralFieldHasLocalSemanticsAndAnExplicitTranslationPlan() {
        val cases = mapOf<String, Any>("show" to "reading", "wtr" to true, "where" to "on-device", "author" to listOf("B"), "series" to listOf("Orbit"), "tags" to listOf("space"),
            "length" to mapOf("min" to 100, "max" to 200), "len" to mapOf("max" to 200), "rating" to mapOf("min" to 4), "added" to mapOf("min" to "2026-01-01"),
            "group" to "author", "sort" to "title", "dir" to "desc", "q" to "moon A")
        for ((field, value) in cases) {
            val filter = mapOf(field to value)
            LibraryFilter.validate(filter)
            assertTrue(field, LibraryFilter.matches(book, filter))
            val (translated, local) = BookOrbitLibrary.translate(filter)
            assertTrue("$field must be translated or residual", field in local || translated.isNotEmpty())
        }
        for (f in listOf(mapOf("show" to "finished"), mapOf("where" to "server-only"), mapOf("author" to listOf("C")), mapOf("series" to listOf("Else")), mapOf("tags" to listOf("No")),
            mapOf("length" to mapOf("min" to 201)), mapOf("rating" to mapOf("max" to 3)), mapOf("added" to mapOf("max" to "2025-01-01")), mapOf("q" to "absent"))) assertFalse(f.toString(), LibraryFilter.matches(book, f))
        assertFalse(LibraryFilter.matches(book + ("on_device" to null), mapOf("where" to "server-only")))
        assertFalse(LibraryFilter.matches(book + ("pages" to null), mapOf("length" to mapOf("min" to 1))))
        assertFalse(LibraryFilter.matches(book + ("want_to_read" to false), mapOf("wtr" to true)))
        assertEquals(mapOf("author" to "A"), BookOrbitLibrary.translate(mapOf("author" to listOf("A"))).first)
        assertEquals(mapOf("series" to "Orbit"), BookOrbitLibrary.translate(mapOf("series" to listOf("Orbit"))).first)
        assertEquals("finished", BookOrbitLibrary.translate(mapOf("show" to "finished")).first["readStatus"])
        for ((neutral, backend) in mapOf("title" to "title", "author" to "author", "last" to "recently_read", "added" to "recently_added", "series" to "series")) {
            assertEquals(mapOf("sort" to backend, "order" to "desc"), BookOrbitLibrary.translate(mapOf("sort" to neutral, "dir" to "desc")).first)
        }
        for (field in listOf("where", "tags", "length", "rating", "added", "group", "q", "wtr")) assertTrue(BookOrbitLibrary.translate(mapOf(field to cases[field])).second.contains(field))
    }
    @Test fun groupsSortsTiesNullsAndSourceOrderAreDeterministic() {
        assertEquals("A", LibraryFilter.group(book, mapOf("group" to "author")))
        assertEquals("Orbit", LibraryFilter.group(book, mapOf("group" to "series")))
        assertEquals("", LibraryFilter.group(book, mapOf("group" to "none")))
        assertEquals("No series", LibraryFilter.group(emptyMap(), mapOf("group" to "series")))
        for ((sort, field) in mapOf("title" to "title", "author" to "authors", "last" to "last_read", "added" to "added", "rating" to "rating", "order" to "rank", "match" to "match", "series" to "series_position")) {
            val small: Any = if (field in setOf("rating", "rank", "match")) 1 else if (field == "authors") listOf("A") else "2"
            val large: Any = if (field in setOf("rating", "rank", "match")) 9 else if (field == "authors") listOf("Z") else if (field == "series_position") "10" else "9"
            val x=book + (field to small); val y=book + (field to large)
            assertTrue(sort, LibraryFilter.comparator(mapOf("sort" to sort)).compare(x,y)<0)
            assertTrue(sort, LibraryFilter.comparator(mapOf("sort" to sort,"dir" to "desc")).compare(x,y)>0)
            assertTrue(sort, LibraryFilter.comparator(mapOf("sort" to sort,"dir" to "desc")).compare(x, book + (field to null))<0)
        }
        assertTrue(LibraryFilter.comparator(emptyMap<Any,Any>()).compare(book + ("key" to "a"),book)<0)
        assertTrue(LibraryFilter.comparator(mapOf("group" to "author", "sort" to "rating", "dir" to "desc")).compare(book, book + ("authors" to listOf("Z")))<0)
    }
    @Test fun backendObjectsCannotEscapeAsNeutralDisplayFields() {
        val backend=mapOf("downloadUrl" to "/private")
        val row=BookOrbitLibrary.summary(owner,mapOf("id" to 1,"tags" to listOf(backend,"Space"),"formats" to listOf(backend,"epub"),"rating" to backend,"progressPercentage" to backend),0,null)
        assertEquals(listOf("Space"),row["tags"]); assertEquals(listOf("epub"),row["formats"])
        assertNull(row["rating"]); assertNull(row["progress"])
        assertFalse(row.toString().contains("downloadUrl"))
        val unknown=BookOrbitLibrary.summary(owner,mapOf("id" to 1,"readStatus" to "future-state"),0,null)
        assertEquals("unknown",unknown["status"]); assertEquals("future-state",unknown["status_raw"])
    }
    @Test fun modelByteStringsPreserveUnicodeSearchAndCaseFolding() {
        val b=book + ("title" to LuaValue.str("Étoiles")) + ("authors" to listOf(LuaValue.str("Zoë")))
        assertTrue(LibraryFilter.matches(b,mapOf("q" to LuaValue.str("étoiles ZOË"))))
        assertTrue(LibraryFilter.matches(b,mapOf("author" to listOf(LuaValue.str("ZOË")))))
    }
    @Test fun recordedCatalogSectionsUseTheAdaptersActualSeriesIdentity() {
        val fx=org.json.JSONObject(File("../../../shared/fixtures/catalog/bulk-refresh/catalog.json").readText())
        store().use { st ->
            seed(st)
            val section=fx.getJSONObject("sections").getJSONArray("series").getJSONObject(0)
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id) VALUES(1,'series',0,?)",section.getString("id"))
            st.db().exec("INSERT INTO bulk_members(g,kind,value,id) VALUES(1,'seriesId',?,1)",section.getLong("seriesId").toString())
            val source=mapOf("kind" to "series","key" to BookOrbitLibrary.key(owner,"series",section.getLong("seriesId")))
            assertEquals(1L,read(st,mapOf("op" to "counts","source" to source))["total"])
            val author=mapOf("kind" to "author","key" to "A")
            assertEquals(5L,read(st,mapOf("op" to "counts","source" to author))["total"])
            assertEquals(0L,read(st,mapOf("op" to "counts","source" to author,"query" to mapOf("author" to listOf("Other"))))["total"])
        }
    }
    @Test fun backendProjectionImplementationStaysInItsServerAdapterPackage() {
        assertEquals("net.fledgewing.orbitcompanion.server.bookorbit.BookOrbitLibrary",BookOrbitLibrary::class.java.name)
    }
    @Test fun bookListSourcesAreCountedPagedAndCapabilityGated() {
        store().use { st ->
            assertEquals(false,(read(st,mapOf("op" to "sources","category" to "series"))["freshness"] as Map<*,*>)["saved"])
            seed(st)
            for (i in 1..13) {
                st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'smart-scopes',?,?,?,?)",i,"$i","List $i",i)
                st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'series',?,?,?,?)",i,"series:$i","Series $i",i)
                st.db().exec("INSERT INTO bulk_members(g,kind,value,id) VALUES(1,'seriesId',?,1)","$i")
            }
            val builtin=read(st,mapOf("op" to "sources","category" to "builtin","limit" to 6))
            val rows=(builtin["items"] as List<*>).map { it as Map<*,*> }
            assertEquals(6,rows.size)
            assertEquals(5L,rows.first { it["src"]=="custom" }["count"])
            assertEquals(0L,rows.first { it["src"]=="reading" }["count"])
            assertEquals(1L,rows.first { it["src"]=="wtr" }["count"])
            assertNull(rows.first { it["src"]=="device" }["count"])
            val gated=read(st,mapOf("op" to "sources","category" to "builtin","allow_wtr" to false,"allow_device" to false))
            assertEquals(6,(gated["items"] as List<*>).size)
            assertTrue((read(st,mapOf("op" to "sources","category" to "lists","allow_lists" to false))["items"] as List<*>).isEmpty())
            for (category in listOf("series","lists")) {
                val page=read(st,mapOf("op" to "sources","category" to category,"offset" to 6,"limit" to 24))
                val items=page["items"] as List<*>
                assertEquals(6,items.size); assertEquals(13L,page["total"]); assertEquals(12L,page["next"])
                val row=items.first() as Map<*,*>
                assertEquals(7L,row["count"])
                val kind=if (category=="series") "series" else "list"
                val sourceKey=row["src"].toString().removePrefix("$kind:")
                assertEquals(BookOrbitLibrary.key(owner,kind,7),sourceKey)
                if (kind=="series") assertEquals(1L,read(st,mapOf("op" to "counts","source" to mapOf("kind" to kind,"key" to sourceKey)))["total"])
                assertTrue(LuaValue.encode(page).size<=16384)
                assertEquals(1,(read(st,mapOf("op" to "sources","category" to category,"offset" to 12))["items"] as List<*>).size)
            }
            val authors=read(st,mapOf("op" to "sources","category" to "authors"))
            val author=(authors["items"] as List<*>).single() as Map<*,*>
            assertEquals("author:A",author["src"]); assertEquals(5L,author["count"])
            assertEquals(1L,authors["total"])
        }
    }
    @Test fun sourceNamesKeepUnicodeAndNeverSplitUtf8AtTheConfigLimit() {
        store().use { st ->
            seed(st)
            val title="星の本棚".repeat(10)
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'series',0,'series:1',?,1)",title)
            val row=(read(st,mapOf("op" to "sources","category" to "series"))["items"] as List<*>).single() as Map<*,*>
            val label=row["title"] as String
            assertTrue(label.length<=80)
            assertEquals(title.take(26),LuaValue.utf8(label))
            assertFalse(LuaValue.utf8(label).contains('\uFFFD'))
        }
    }
    @Test fun alsoReadingExcludesTheHeroBeforeAnyFilterSortOrPaging() {
        store().use { st ->
            seed(st)
            for ((id,title,date) in listOf(Triple(10L,"Z hero","2026-11-26"),Triple(11L,"A other","2026-11-25"))) {
                st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(mapOf(
                    "id" to id,"title" to title,"authors" to listOf("A"),"readStatus" to "reading","lastReadAt" to date)))
            }
            val hero=(read(st,mapOf("op" to "window","source" to "reading","limit" to 1))["items"] as List<*>).single() as Map<*,*>
            assertEquals(BookOrbitLibrary.key(owner,"book",10),hero["key"])
            for (sort in listOf("title","last","author","order")) {
                val args=mapOf("op" to "window","source" to "reading","exclude_current" to true,"query" to mapOf("sort" to sort),"limit" to 1)
                val first=read(st,args)
                val second=read(st,args+mapOf("offset" to 1))
                assertEquals(2L,first["total"])
                val keys=((first["items"] as List<*>)+(second["items"] as List<*>)).map { (it as Map<*,*>)["key"] }
                assertEquals(2,keys.distinct().size); assertFalse(keys.contains(hero["key"]))
            }
            val filtered=read(st,mapOf("op" to "window","source" to "reading","exclude_current" to true,"query" to mapOf("q" to "hero")))
            assertEquals(0L,filtered["total"])
            val facet=read(st,mapOf("op" to "facets","source" to "reading","exclude_current" to true,"field" to "author"))
            assertEquals(2L,facet["total"])
            assertEquals(2L,((facet["items"] as List<*>).single() as Map<*,*>)["count"])
            val shows=read(st,mapOf("op" to "facets","source" to "reading","exclude_current" to true,"field" to "show"))
            val reading=(shows["items"] as List<*>).map { it as Map<*,*> }.single { it["value"]=="reading" }
            assertEquals(2L,reading["count"])
        }
    }
    private fun store() = CacheStore(Files.createTempDirectory("library-test").toFile(), {}) { JdbcSql(it) }.also { it.own(owner) }
    private fun seed(st: CacheStore) {
        st.setMeta("bulk_active", 1); st.setMeta("bulk_at", 1234); st.setMeta("bulk_complete", 1)
        for (i in 1L..5L) {
            val raw=mapOf("id" to i, "title" to "Book $i", "authors" to listOf("A"), "readStatus" to when(i) { 1L -> "reading"; 2L -> "read"; 3L -> "want_to_read"; else -> "unread" }, "addedAt" to "2026-11-0$i")
            st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",i,LuaValue.encode(raw))
        }
    }
    private fun read(st: CacheStore, args: Map<String,Any?>): Map<*,*> {
        val request=String(LuaValue.encode(args),Charsets.ISO_8859_1)
        LibraryReadModel(st, {99}, {}).publish(owner,listOf(request))
        return st.db().query("SELECT body FROM library_views WHERE owner=? AND request=?", owner,request) { LuaValue.parse(it.bytes(0)!!) as Map<*,*> }.single()
    }
    @Test fun homeSummaryAndBatteryDoNotInventMissingLocalHistory() {
        store().use { st ->
            assertEquals(false,(read(st,mapOf("op" to "library.summary"))["freshness"] as Map<*,*>)["saved"])
            seed(st)
            val summary=read(st,mapOf("op" to "library.summary"))
            assertEquals(5L,summary["total"])
            assertEquals(0L,summary["on_device"])
            val battery=read(st,mapOf("op" to "battery"))
            assertEquals(false,(battery["freshness"] as Map<*,*>)["saved"])
            assertFalse(battery.containsKey("level")); assertNull(battery["hours_usual_use"])
            assertTrue(LuaValue.encode(battery).size<=LibraryReadModel.MAX_BYTES)
        }
    }
    @Test fun modeEstimatesAreSmallHonestWorkerSnapshots() {
        store().use { st ->
            val result = read(st, mapOf("op" to "mode-estimates", "limit" to 3))
            val items = result["items"] as List<*>
            assertEquals(listOf("saver", "balanced", "current"), items.map { (it as Map<*, *>)["id"] })
            for (item in items) {
                assertEquals(false, (item as Map<*, *>)["measured"])
                assertEquals("Estimate available after measured use", item["text"])
            }
            assertTrue(LuaValue.encode(result).size < 1024)
            assertEquals(1, (read(st, mapOf("op" to "mode-estimates", "limit" to 1))["items"] as List<*>).size)
        }
    }

    @Test fun homeListsAreBoundedNeutralAndNotEmptyUntilMembershipIsSaved() {
        store().use { st ->
            assertEquals("Not saved yet",read(st,mapOf("op" to "lists"))["empty"])
            seed(st)
            for (i in 1..10) st.db().exec("INSERT INTO bulk_sections(g,section,pos,id,name,n) VALUES(1,'smart-scopes',?,?,?,?)",i,i.toString(),"List $i",i*2)
            val result=read(st,mapOf("op" to "lists","limit" to 3,"offset" to 2))
            val rows=result["items"] as List<*>
            assertEquals(3,rows.size)
            val first=rows[0] as Map<*,*>
            assertEquals("List 3",first["title"]); assertEquals(6L,first["count"])
            assertEquals(BookOrbitLibrary.key(owner,"list",3),first["key"])
            assertFalse(first.containsKey("id"))
            st.setMeta("bulk_complete",null)
            assertEquals("Not saved yet",read(st,mapOf("op" to "lists"))["empty"])
        }
    }
    @Test fun projectionEventsOnlyFireWhenAnOwnedSnapshotChanges() {
        store().use { st ->
            seed(st)
            val model=LibraryReadModel(st,{99},{})
            val request=String(LuaValue.encode(mapOf("op" to "lists")),Charsets.ISO_8859_1)
            assertTrue(model.publish(owner,listOf(request)))
            assertFalse(model.publish(owner,listOf(request)))
            assertFalse(model.publish("other",listOf(request)))
        }
    }
    @Test fun readingStatsUsesExistingBoundedOwnerScopedProjection() {
        store().use { st ->
            val request=String(LuaValue.encode(mapOf("op" to "reading.stats", "limit" to 1, "bytes" to 16384)),Charsets.ISO_8859_1)
            var calls=0
            val model=LibraryReadModel(st,{99},{},readingStats={ calls++; mapOf("state" to "empty", "hours" to List(24) { 0 }) })
            model.publish("wrong-owner",listOf(request)); assertEquals(0,calls)
            model.publish(owner,listOf(request)); assertEquals(1,calls)
            val result=st.db().query("SELECT body FROM library_views WHERE owner=? AND request=?",owner,request) { it.bytes(0)!! }.single()
            assertTrue(result.size<=16384)
            assertEquals("empty",(LuaValue.parse(result) as Map<*,*>)["state"])

        }
    }
    @Test fun projectionsDistinguishMissingFromEmptyAndFilterBeforePaging() {
        store().use { st ->
            assertEquals("Not saved yet",read(st,mapOf("op" to "window","source" to "reading"))["empty"])
            seed(st)
            val r=read(st,mapOf("op" to "window","source" to "library/all","query" to mapOf("show" to "unread","sort" to "title","dir" to "desc"),"offset" to 1,"limit" to 1))
            assertEquals(3L,r["total"]); assertEquals(1,(r["items"] as List<*>).size)
            assertEquals("Book 4",((r["items"] as List<*>).single() as Map<*,*>)["title"])
            assertEquals("No books",read(st,mapOf("op" to "window","source" to "reading","query" to mapOf("show" to "finished")))["empty"])
            assertEquals(1L,read(st,mapOf("op" to "counts","source" to "want-to-read"))["total"])
            assertEquals(1L,read(st,mapOf("op" to "counts","source" to "finished"))["total"])
            assertEquals("Book 5",((read(st,mapOf("op" to "window","source" to "recently-added","limit" to 1))["items"] as List<*>).single() as Map<*,*>)["title"])
            assertEquals("Book 3",((read(st,mapOf("op" to "window","source" to "search","query" to mapOf("q" to "Book 3")))["items"] as List<*>).single() as Map<*,*>)["title"])
        }
    }
    @Test fun localLedgerIsOwnerScopedAndCheckedOnTheWorker() {
        store().use { st ->
            seed(st)
            assertEquals("Not saved yet",read(st,mapOf("op" to "window","source" to "on-device"))["empty"])
            val file=File(st.root,"one.epub").apply { writeText("fixture") }
            val ask=File(st.root,"copies/ask.lua").apply { parentFile!!.mkdirs() }
            fun ledger(o: String) = ask.writeBytes(LuaValue.encode(mapOf("owner" to o,"books" to listOf(mapOf("book_id" to 1,"path" to file.path)))))
            ledger(owner)
            assertEquals(1L,read(st,mapOf("op" to "library.summary"))["on_device"])
            assertEquals(1L,read(st,mapOf("op" to "counts","source" to "on-device"))["total"])
            val row=(read(st,mapOf("op" to "window","source" to "on-device"))["items"] as List<*>).single() as Map<*,*>
            assertEquals(file.path,row["local_path"])
            assertEquals(4L,read(st,mapOf("op" to "counts","source" to "all","query" to mapOf("where" to "server-only")))["total"])
            file.delete(); assertEquals("No books",read(st,mapOf("op" to "window","source" to "on-device"))["empty"])
            ledger("other"); assertEquals("Not saved yet",read(st,mapOf("op" to "window","source" to "on-device"))["empty"])
        }
    }
    @Test fun identityCapabilitiesDetailsJobsAndAccountIsolation() {
        store().use { st ->
            seed(st)
            val caps=read(st,mapOf("op" to "capabilities")); assertEquals(false,(caps["lists"] as Map<*,*>)["save"])
            val key=BookOrbitLibrary.key(owner,"book",1)
            assertNull(BookOrbitLibrary.id(owner,"book","$key:2"))
            assertNull(BookOrbitLibrary.id(owner,"book",BookOrbitLibrary.key(owner,"file",1)))
            assertEquals("reading",read(st,mapOf("op" to "status","key" to key))["status"])
            assertEquals("missing",read(st,mapOf("op" to "book","key" to BookOrbitLibrary.key("other","book",1)))["error"])
            st.putDetail(1,mapOf("id" to 1,"description" to "<p>Plain text</p>","files" to listOf(mapOf("id" to 4,"format" to "epub","downloadUrl" to "/private"))),100)
            val detail=(read(st,mapOf("op" to "book","key" to key))["items"] as List<*>).single() as Map<*,*>
            assertEquals("Plain text",detail["description"]); assertFalse(detail.toString().contains("downloadUrl"))
            assertEquals(0L,read(st,mapOf("op" to "job","key" to BookOrbitLibrary.key(owner,"job","refresh")))["pending"])
            st.own("other"); assertEquals(0L,st.db().query("SELECT count(*) FROM library_views") { it.long(0) }.single())
            LibraryReadModel(st,{99},{}).publish(owner,listOf("{op=\"capabilities\"}"))
            assertEquals(0L,st.db().query("SELECT count(*) FROM library_views") { it.long(0) }.single())
        }
    }
    @Test fun incompleteMembershipIsNotAnEmptySourceAndRankIsPreserved() {
        store().use { st ->
            seed(st)
            st.setMeta("bulk_complete",null)
            val source=mapOf("kind" to "list","key" to BookOrbitLibrary.key(owner,"list",7))
            assertEquals("Not saved yet",read(st,mapOf("op" to "window","source" to source))["empty"])
            st.setMeta("bulk_complete",1)
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id) VALUES(1,'smart-scopes',0,'7')")
            for ((id,rank) in listOf(3L to 0,1L to 1)) st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,'smartScopeId','7',?,?)",id,LuaValue.encode(mapOf("_booksyncRank" to rank)))
            val items=read(st,mapOf("op" to "window","source" to source))["items"] as List<*>
            assertEquals(listOf("Book 3","Book 1"),items.map { (it as Map<*,*>)["title"] })
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id) VALUES(1,'series',0,'series:9')")
            st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,'seriesId','9',1,?)",LuaValue.encode(mapOf("seriesName" to "Secondary","seriesIndex" to "2")))
            val series=mapOf("kind" to "series","key" to BookOrbitLibrary.key(owner,"series",9))
            assertEquals(listOf("Secondary"),((read(st,mapOf("op" to "window","source" to series))["items"] as List<*>).single() as Map<*,*>)["series"])
        }
    }
    @Test fun facetCountsExcludeOnlyTheOpenPickerAndKeepSelectedZeroValues() {
        store().use { st ->
            seed(st)
            fun put(id: Long, author: String, pages: Int, tags: List<String>) {
                st.db().exec("INSERT OR REPLACE INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(mapOf("id" to id,"title" to "Book $id","authors" to listOf(author),"pageCount" to pages,"seriesName" to author,"tags" to tags,"rating" to 4,"readStatus" to "unread")))
            }
            put(1,"A",200,listOf("Space","Space")); put(2,"B",300,listOf("Space")); put(3,"C",220,listOf("Other"))
            val query=mapOf("len" to mapOf("max" to 249),"author" to listOf("B","Gone"))
            val r=read(st,mapOf("op" to "facets","field" to "author","source" to "all","query" to query))
            assertEquals(0L,r["total"])
            val rows=(r["items"] as List<*>).map { it as Map<*,*> }
            assertEquals(listOf("A","C","B","Gone"),rows.map { it["value"] })
            assertEquals(listOf(1L,1L,0L,0L),rows.map { it["count"] })
            assertEquals(listOf(false,false,true,true),rows.map { it["selected"] })
            assertEquals(r["total"],read(st,mapOf("op" to "counts","source" to "all","query" to query))["total"])
            for ((field, value) in mapOf("series" to "B","tags" to "Space")) {
                val f=mapOf(field to listOf(value),"len" to mapOf("max" to 249))
                val facets=read(st,mapOf("op" to "facets","field" to field,"source" to "all","query" to f))
                val options=(facets["items"] as List<*>).map { it as Map<*,*> }
                assertEquals(1L,options.first { it["value"] == if (field=="series") "A" else "Space" }["count"])
            }
            val lengths=read(st,mapOf("op" to "facets","field" to "len","source" to "all","query" to query))
            val options=(lengths["items"] as List<*>).map { it as Map<*,*> }
            assertEquals(1L,options.first { it["id"]=="medium" }["count"])
            assertEquals(0L,options.first { it["id"]=="short" }["count"])
            val scoped=read(st,mapOf("op" to "facets","field" to "author","source" to mapOf("kind" to "author","key" to "B")))
            assertEquals(listOf("B"),(scoped["items"] as List<*>).map { (it as Map<*,*>)["value"] })
        }
    }
    @Test fun facetCountsAndTicksUseTheSameUnicodeCaseFoldingAsResults() {
        val first=LuaValue.str("Étoiles"); val second=LuaValue.str("ÉTOILES")
        val facets=LibraryFacets("author",mapOf("author" to listOf(second)),0)
        for (author in listOf(first,second)) facets.include(book + ("authors" to listOf(author)))
        val rows=facets.page(0,8)["items"] as List<*>
        assertEquals(1,rows.size)
        val row=rows.single() as Map<*,*>
        assertEquals(2,row["count"]); assertEquals(true,row["selected"])
        assertEquals(listOf(second),row["selected_values"])
        val label=LibraryFacets("rating",emptyMap(),0).page(0,8)["items"] as List<*>
        assertTrue(label.map { LuaValue.utf8((it as Map<*,*>)["label"].toString()) }.contains("3★ and up"))
    }
    @Test fun everyRadioFacetUsesTheOtherFiltersAndReturnsTheSameResultTotal() {
        val now=java.time.Instant.parse("2026-11-25T00:00:00Z").epochSecond
        val books=listOf(book,book + mapOf("pages" to 450,"rating" to 5,"on_device" to false,"added" to "2026-01-01"))
        for ((field, choice) in mapOf("show" to "finished","where" to "server-only","len" to mapOf("max" to 249),"rating" to mapOf("min" to 5),"added" to mapOf("min" to "2026-11-01"))) {
            val facets=LibraryFacets(field,mapOf(field to choice,"tags" to listOf("Space")),now)
            books.forEach(facets::include)
            val options=(facets.page(0,24)["items"] as List<*>).map { it as Map<*,*> }
            assertEquals(field,2,options.first { it["id"]=="any" }["count"])
            assertTrue(options.any { (it["count"] as Int)>0 })
            assertTrue(options.dropWhile { (it["count"] as Int)>0 }.all { it["count"]==0 })
        }
        val dates=LibraryFacets("added",emptyMap(),now)
        dates.include(book + ("added" to "2026-11-24")); dates.include(book + ("added" to "2026-10-30"))
        assertEquals(listOf(2,1,2,2),(dates.page(0,24)["items"] as List<*>).map { (it as Map<*,*>)["count"] })
        assertTrue(LibraryFilter.matches(book,mapOf("show" to "want-to-read")))
        assertFalse(LibraryFilter.matches(book + ("want_to_read" to false),mapOf("show" to "want-to-read")))
    }
    @Test fun facetPaginationCapsRowsBytesAndTreatsUnknownDeviceCoverageAsUnavailable() {
        store().use { st ->
            seed(st)
            for (i in 1L..40L) st.db().exec("INSERT OR REPLACE INTO bulk_books(g,id,item) VALUES(1,?,?)",i,LuaValue.encode(mapOf("id" to i,"authors" to listOf("Author %02d".format(i)))))
            val args=mapOf("op" to "facets","field" to "author","source" to "all","limit" to 999)
            val first=read(st,args)
            assertEquals(24,(first["items"] as List<*>).size); assertEquals(40L,first["total"]); assertEquals(24L,first["next"])
            assertEquals(16,(read(st,args + ("offset" to 24))["items"] as List<*>).size)
            assertEquals("budget",read(st,args + ("bytes" to 256))["error"])
            assertEquals("unsupported",read(st,args + ("field" to "unsupported"))["error"])
            assertEquals(false,(read(st,args + ("field" to "where"))["freshness"] as Map<*,*>)["saved"])
            val ledger=File(st.root,"copies/ask.lua"); ledger.parentFile!!.mkdirs()
            ledger.writeBytes(LuaValue.encode(mapOf("owner" to owner,"books" to emptyList<Any>())))
            assertEquals(40L,((read(st,args + ("field" to "where"))["items"] as List<*>).map { it as Map<*,*> }.first { it["id"]=="server-only" })["count"])
        }
    }
    @Test fun adapterReadsAlsoRejectAnOldOwnerOutsideThePublisher() {
        store().use { st ->
            seed(st)
            val adapter: ServerAdapter = BookOrbitProjection(st)
            assertEquals(1, (adapter.catalog(owner, emptyMap(), 1)["items"] as List<*>).size)
            assertEquals("unauthorized", adapter.catalog("another-account", emptyMap(), 1)["error"])
            st.own("another-account")
            assertEquals("unauthorized", adapter.capabilities(owner)["error"])
        }
    }
    @Test fun materializationEnforcesRowAndByteLimitsAndRejectsMalformedFilters() {
        store().use { st ->
            seed(st)
            assertEquals(1,(read(st,mapOf("op" to "window","source" to "all","limit" to 1))["items"] as List<*>).size)
            assertEquals("budget",read(st,mapOf("op" to "window","source" to "all","bytes" to 256))["error"])
            for (filter in listOf(mapOf("extra" to 1),mapOf("where" to "wrong"),mapOf("length" to mapOf("min" to 10,"max" to 1)))) assertEquals("unsupported",read(st,mapOf("op" to "window","source" to "all","query" to filter))["error"])
            val sizes=st.db().query("SELECT length(body) FROM library_views") { it.long(0)!! }
            assertTrue(sizes.all { it<=16384 })
        }
    }
    @Test fun accountOperationsAreOwnerScopedNormalizedAndBudgeted() {
        store().use { st ->
            var reads = 0
            val model = LibraryReadModel(st, {99}, {}, accountState = { mapOf("signedIn" to true) }, accountStats = { requested ->
                assertEquals(owner, requested); reads++
                mapOf("hours" to List(24) { 1L }, "sessions" to mapOf("count" to 2, "longest_seconds" to 90))
            })
            fun request(op: String, bytes: Int = 16384) = String(LuaValue.encode(mapOf("op" to op, "limit" to 1, "bytes" to bytes)), Charsets.ISO_8859_1)
            val requests = listOf(request("account.state"), request("capabilities"), request("reading.stats"))
            assertFalse(model.publish("other", requests)); assertEquals(0, reads)
            assertTrue(model.publish(owner, requests))
            val values = st.db().query("SELECT request,body FROM library_views WHERE owner=?", owner) { it.text(0)!! to it.bytes(1)!! }.toMap()
            assertTrue(values.values.all { it.size <= 16384 })
            val state = LuaValue.parse(values.getValue(requests[0])) as Map<*, *>
            assertEquals(mapOf("signedIn" to true), state)
            val caps = LuaValue.parse(values.getValue(requests[1])) as Map<*, *>
            assertEquals(true, (caps["account"] as Map<*, *>)["signedIn"])
            assertEquals(true, (caps["stats"] as Map<*, *>)["hours"])
            assertEquals(false, (caps["stats"] as Map<*, *>)["yearReview"])
            assertFalse(String(values.getValue(requests[2])).contains("accessToken"))
        }
    }

    @Test fun independentLoginCapabilitiesDescribeOnlyTheirAvailableOperations() {
        store().use { st ->
            var opds = true
            var sync = false
            val model = LibraryReadModel(st,{99},{},accountState = {
                mapOf("owner" to owner,"opds" to mapOf("available" to opds),"sync" to mapOf("available" to sync))
            })
            val request = String(LuaValue.encode(mapOf("op" to "capabilities")),Charsets.ISO_8859_1)
            fun caps(): Map<*,*> {
                model.publish(owner,listOf(request))
                return st.db().query("SELECT body FROM library_views WHERE owner=? AND request=?",owner,request) { LuaValue.parse(it.bytes(0)!!) as Map<*,*> }.single()
            }
            val catalog = caps()
            assertEquals(true,catalog["catalog"]); assertEquals(true,catalog["download"])
            assertEquals(false,(catalog["progress"] as Map<*,*>)["write"])
            opds = false; sync = true
            val positions = caps()
            assertEquals(false,positions["catalog"]); assertEquals(false,positions["download"])
            assertEquals(true,(positions["progress"] as Map<*,*>)["write"])
        }
    }

}
