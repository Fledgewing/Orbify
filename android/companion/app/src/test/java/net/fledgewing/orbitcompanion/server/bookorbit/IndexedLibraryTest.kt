// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import org.junit.Assert.*
import org.junit.Test
import java.nio.file.Files

class IndexedLibraryTest {
    private val owner="synthetic"
    private fun store()=CacheStore(Files.createTempDirectory("indexed-library").toFile(),{}){JdbcSql(it)}.also {
        it.own(owner);it.setMeta("bulk_active",1);it.setMeta("bulk_complete",1)
    }
    private fun raw(id: Long)=mapOf<String,Any?>("id" to id,"title" to if(id%11==0L)null else "Book ${id%100}",
        "authors" to listOf(if(id%7==0L)"ÉCRIVAIN" else if(id%13==0L)"écrivain" else "Author ${id%1501}"),"seriesName" to "Series ${id%801}","seriesId" to (id%801),
        "seriesIndex" to (id%8).toString(),"readStatus" to listOf("unread","read","reading","rereading","on_hold","abandoned","want_to_read")[(id%7).toInt()],
        "pageCount" to id%900,"rating" to id%6,"tags" to listOf("Tag ${id%5}"),"addedAt" to "2026-11-${id%28+1}")
    @Test fun publicationReadsWorkflowAndFileLedgerOnceAndNextBatchSeesChanges() {
        store().use { st ->
            for(id in 1L..6)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(raw(id)+mapOf("readStatus" to "unread")))
            var workflowReads=0;var ledgerReads=0
            var overrides=mapOf(1L to CatalogStatusOverride("read",true))
            var paths:Map<Long,String>?=mapOf(1L to "synthetic/first.epub")
            val adapter=BookOrbitProjection(st,readOverrides={workflowReads++;overrides},readLocalPaths={ledgerReads++;paths})
            val requests=listOf(mapOf("op" to "window","source" to "all","limit" to 6),mapOf("op" to "counts","source" to "all"))
                .map{String(LuaValue.encode(it),Charsets.ISO_8859_1)}
            val model=LibraryReadModel(st,log={},adapter=adapter,readingStats={emptyMap()},changedEvent={})
            model.publish(owner,requests)
            // Six cover-enrichment calls, plus the window and counts, share the
            // same workflow read and the same local-file snapshot.
            assertEquals(1,workflowReads);assertEquals(1,ledgerReads)
            fun saved()=st.db().query("SELECT body FROM library_views WHERE owner=? AND request=?",owner,requests.first()){LuaValue.parse(it.bytes(0)!!) as Map<*,*>}.single()
            fun first()=(saved()["items"] as List<*>).first() as Map<*,*>
            assertEquals("finished",first()["status"]);assertEquals("synthetic/first.epub",first()["local_path"])
            overrides=emptyMap();paths=emptyMap()
            model.publish(owner,requests)
            assertEquals(2,workflowReads);assertEquals(2,ledgerReads)
            assertEquals("unread",first()["status"]);assertNull(first()["local_path"])
            // Direct calls keep their existing freshness semantics; only an
            // explicitly acquired publication scope retains provider input.
            adapter.project(owner,mapOf("op" to "counts","source" to "all"))
            adapter.project(owner,mapOf("op" to "counts","source" to "all"))
            assertEquals(4,workflowReads);assertEquals(4,ledgerReads)
        }
    }
    @Test fun tenThousandBookWindowsDecodeOnlyTheSelectedPageAndMatchNeutralSemantics() {
        store().use { st ->
            val all=(1L..10020).map { BookOrbitLibrary.summary(owner,raw(it),it,null) }
            st.transaction { for(id in 1L..10020)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(raw(id))) }
            IndexedLibrary.ensure(st,owner,1)
            val adapter=BookOrbitProjection(st)
            val baselineStart=System.nanoTime()
            val baseline=adapter.personalCatalog(owner)["items"] as List<*>
            println("PERF host baseline catalog books=${baseline.size} decoded=${baseline.size} ms=${(System.nanoTime()-baselineStart)/1000000}")
            val queries=listOf(emptyMap(),mapOf("sort" to "title"),mapOf("sort" to "author","dir" to "desc"),
                mapOf("q" to "book 7","sort" to "match"),mapOf("author" to listOf("écrivain")),
                mapOf("show" to "reading","rating" to mapOf("min" to 2)),mapOf("group" to "series","sort" to "rating","dir" to "desc"),
                mapOf("show" to "finished","length" to mapOf("max" to 200)),mapOf("sort" to "match"))
            for(query in queries) {
                val expected=all.map { b ->
                    val q=(query["q"] as? String).orEmpty();val title=(b["title"] as? String).orEmpty().lowercase()
                    b+mapOf("match" to when {title==q->0;title.startsWith(q)->1;q in title->2;else->3})
                }.filter {LibraryFilter.matches(it,query)}.sortedWith(LibraryFilter.comparator(query))
                val start=System.nanoTime()
                val result=adapter.project(owner,mapOf("op" to "window","source" to "all","query" to query,"offset" to 17,"limit" to 6))
                val actual=(result["items"] as List<*>).map { (it as Map<*,*>)["key"] }
                assertEquals(query.toString(),expected.drop(17).take(6).map {it["key"]},actual)
                assertEquals(expected.size.toLong(),result["total"])
                println("PERF indexed window books=10020 rows=${actual.size} ms=${(System.nanoTime()-start)/1000000}")
                val counts=adapter.project(owner,mapOf("op" to "counts","source" to "all","query" to query))
                assertEquals(expected.size.toLong(),counts["total"])
            }
            for(group in listOf("author","series")) {
                val query=mapOf("group" to group,"sort" to "title","dir" to "desc")
                val expected=SeriesPresentation.groups(all,query,17,12)
                val start=System.nanoTime()
                val actual=adapter.project(owner,mapOf("op" to "groups","source" to "all","query" to query,"offset" to 17,"limit" to 12))
                assertEquals((expected["group_total"] as Number).toLong(),actual["group_total"])
                val expectedRows=expected["items"] as List<*>
                val actualRows=actual["items"] as List<*>
                assertEquals(expectedRows.map{(it as Map<*,*>)["title"]},actualRows.map{(it as Map<*,*>)["title"]})
                assertEquals(expectedRows.map{(it as Map<*,*>)["books"]},actualRows.map{(it as Map<*,*>)["books"]})
                println("PERF host indexed groups=$group books=10020 groups=${actualRows.size} ms=${(System.nanoTime()-start)/1000000}")
            }
            // A malformed, unselected catalog blob proves paints never parse the rest
            // of an already materialized 10k generation.
            st.db().exec("DROP TRIGGER library_index_update")
            st.db().exec("UPDATE bulk_books SET item=? WHERE g=1 AND id=10020","invalid".toByteArray())
            assertEquals(6,(adapter.project(owner,mapOf("op" to "window","source" to "all","limit" to 6))["items"] as List<*>).size)
        }
    }
    @Test fun lifecycleStatusOverlaysUpdateOnlyAffectedRowsAndRestoreAfterRemoval() {
        store().use { st ->
            for(id in 1L..30)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(raw(id)))
            fun window(overrides:Map<Long,CatalogStatusOverride>)=IndexedLibrary.project(st,owner,1,mapOf("op" to "window","query" to mapOf("q" to "Book 1"),"limit" to 6),"all",null,null,overrides)!!
            val overlay=mapOf(1L to CatalogStatusOverride("read",true))
            val first=(window(overlay)["items"] as List<*>).first{(it as Map<*,*>)["key"]==BookOrbitLibrary.key(owner,"book",1)} as Map<*,*>
            assertEquals("finished",first["status"]);assertEquals("Not synced",first["status_note"])
            st.db().exec("UPDATE bulk_books SET item=? WHERE g=1 AND id=1",LuaValue.encode(raw(1)+mapOf("title" to "Book 1 updated")))
            val updated=(window(overlay)["items"] as List<*>).first{(it as Map<*,*>)["key"]==BookOrbitLibrary.key(owner,"book",1)} as Map<*,*>
            assertEquals("finished",updated["status"]);assertEquals("Book 1 updated",updated["title"])
            val restored=(window(emptyMap())["items"] as List<*>).first{(it as Map<*,*>)["key"]==BookOrbitLibrary.key(owner,"book",1)} as Map<*,*>
            assertNull(restored["status_note"])
        }
    }
    @Test fun readingPickupAndLocalFiltersUseScalarIndexesAndPreserveCurrentExclusion() {
        store().use { st ->
            val raw=(1L..10020).map { id -> raw(id)+mapOf("lastReadAt" to when(id%3){0L->null;1L->"";else->"2026-11-${id%28+1}"}) }
            st.transaction { for(book in raw)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",book["id"],LuaValue.encode(book)) }
            val paths=(1L..10020 step 2).associateWith { "synthetic/$it.epub" }
            val all=raw.map { b -> val id=b["id"] as Long;BookOrbitLibrary.summary(owner,b,id,id in paths) }
            val current=all.filter{it["status"] in setOf("reading","rereading")}.sortedWith(LibraryFilter.comparator(mapOf("sort" to "last","dir" to "desc"))).first()["key"]
            IndexedLibrary.ensure(st,owner,1)
            for(kind in listOf("reading","pick-back-up","on-device")) {
                val query=mapOf("q" to "Book")
                val expected=all.filter { when(kind){"on-device"->it["on_device"]==true;else->it["status"] in setOf("reading","rereading") && it["key"]!=current} }
                    .map {if(kind=="pick-back-up" && (it["last_read"] as? String).isNullOrBlank())it+mapOf("last_read" to null)else it}
                    .filter{LibraryFilter.matches(it,query)}.sortedWith(LibraryFilter.comparator(query+if(kind=="on-device")emptyMap()else mapOf("sort" to "last","dir" to if(kind=="reading")"desc" else "asc")))
                val start=System.nanoTime()
                val result=IndexedLibrary.project(st,owner,1,mapOf("op" to "window","query" to query,"exclude_current" to true,"offset" to 7,"limit" to 6),kind,null,paths)!!
                assertEquals(expected.size.toLong(),result["total"])
                assertEquals(expected.drop(7).take(6).map{it["key"]},(result["items"] as List<*>).map{(it as Map<*,*>)["key"]})
                println("PERF host indexed source=$kind books=10020 local=5010 rows=6 ms=${(System.nanoTime()-start)/1000000}")
            }
            val server=IndexedLibrary.project(st,owner,1,mapOf("op" to "counts","query" to mapOf("where" to "server-only")),"all",null,paths)!!
            assertEquals(5010L,server["total"])
        }
    }
    @Test fun emptyRangesRejectUnknownValuesAndGroupedPickupKeepsUnknownDatesLast() {
        store().use { st ->
            val raw=(1L..8).map { id -> raw(id)+mapOf("authors" to listOf("One Author"),"seriesName" to null,"seriesId" to null,"readStatus" to "reading",
                "pageCount" to if(id%2==0L)null else 10,"rating" to if(id%2==0L)null else 3,"addedAt" to if(id%2==0L)null else "2026-11-01",
                "lastReadAt" to when(id){1L->"2026-12-01";2L->"2026-11-01";3L->"2026-10-01";4L->"2026-09-01";5L->"";6L->" \t ";else->null}) }
            st.transaction { for(book in raw)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",book["id"],LuaValue.encode(book)) }
            val adapter=BookOrbitProjection(st)
            for(field in listOf("length","rating","added"))assertEquals(4L,adapter.project(owner,mapOf("op" to "counts","source" to "all","query" to mapOf(field to emptyMap<String,Any>())))["total"])
            val result=adapter.project(owner,mapOf("op" to "groups","source" to "pick-back-up","query" to mapOf("group" to "author"),"limit" to 8))
            val group=(result["items"] as List<*>).single() as Map<*,*>
            assertEquals(listOf(4L,3L,2L).map{BookOrbitLibrary.key(owner,"book",it)},(group["books"] as List<*>).map{(it as Map<*,*>)["key"]})
        }
    }
    @Test fun seriesDotsUseContextOrderAndIgnoreOrphanMemberships() {
        store().use { st ->
            st.transaction {
                for(id in 1L..31)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(raw(id)+mapOf("seriesId" to 9,"seriesName" to "One Series")))
                for(id in (1L..30)+999L)st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,'seriesId','9',?,?)",id,LuaValue.encode(mapOf("seriesIndex" to 31-id)))
            }
            val result=BookOrbitProjection(st).project(owner,mapOf("op" to "groups","source" to "all","query" to mapOf("group" to "series"),"limit" to 8))
            val group=(result["items"] as List<*>).single() as Map<*,*>
            assertEquals("Books 1–24 of 30",LuaValue.utf8(group["dot_caption"] as String))
            val expected=(30L downTo 7).map{SeriesPresentation.state(BookOrbitLibrary.summary(owner,raw(it),it,null))}
            assertEquals(expected,group["dots"])
        }
    }
    @Test fun authorGroupsWithEqualFoldedNamesUseSeriesIdentityThenOriginalOrder() {
        store().use { st ->
            val definitions=listOf("a" to 1L,"A" to 9L,"a" to null,"A" to null,
                "b" to null,"B" to null,"C" to null,"c" to 2L)
            val books=definitions.mapIndexed { index,(author,series) ->
                raw(index+1L)+mapOf("authors" to listOf(author),"seriesId" to series)
            }
            st.transaction { for(book in books)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",book["id"],LuaValue.encode(book)) }
            val query=mapOf("group" to "author")
            val expected=SeriesPresentation.groups(books.map {BookOrbitLibrary.summary(owner,it,it["id"] as Long,null)},query,0,24)
            val actual=BookOrbitProjection(st).project(owner,mapOf("op" to "groups","source" to "all","query" to query,"limit" to 24))
            val expectedRows=expected["items"] as List<*>
            val actualRows=actual["items"] as List<*>
            assertEquals(listOf("a","A","b","B","c","C"),expectedRows.map{(it as Map<*,*>)["title"]})
            assertEquals(expectedRows.map{(it as Map<*,*>)["title"]},actualRows.map{(it as Map<*,*>)["title"]})
            assertEquals(expectedRows.map{(it as Map<*,*>)["books"]},actualRows.map{(it as Map<*,*>)["books"]})
        }
    }
    @Test fun itemMutationsInvalidateDerivedKeysAndScopeRankControlsPaging() {
        store().use { st ->
            st.transaction { for(id in 1L..30)st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",id,LuaValue.encode(raw(id))) }
            IndexedLibrary.ensure(st,owner,1)
            st.db().exec("UPDATE bulk_books SET item=? WHERE g=1 AND id=1",LuaValue.encode(raw(1)+mapOf("title" to "Changed book")))
            val adapter=BookOrbitProjection(st)
            assertEquals(1L,adapter.project(owner,mapOf("op" to "counts","source" to "all","query" to mapOf("q" to "Changed")))["total"])
            st.db().exec("INSERT INTO bulk_sections(g,section,pos,id) VALUES(1,'collections',0,'1')")
            for(id in 1L..30)st.db().exec("INSERT INTO bulk_members(g,kind,value,id,context) VALUES(1,'collectionId','1',?,?)",id,LuaValue.encode(mapOf("_booksyncRank" to 30-id)))
            val source=mapOf("kind" to "collection","key" to BookOrbitLibrary.key(owner,"collection",1))
            fun page()=(adapter.project(owner,mapOf("op" to "window","source" to source,"offset" to 2,"limit" to 6))["items"] as List<*>).map{(it as Map<*,*>)["key"]}
            assertEquals((28L downTo 23).map{BookOrbitLibrary.key(owner,"book",it)},page())
            st.db().exec("UPDATE bulk_members SET context=? WHERE g=1 AND kind='collectionId' AND value='1' AND id=1",LuaValue.encode(mapOf("_booksyncRank" to -1)))
            assertEquals((29L downTo 24).map{BookOrbitLibrary.key(owner,"book",it)},page())
        }
    }
}
