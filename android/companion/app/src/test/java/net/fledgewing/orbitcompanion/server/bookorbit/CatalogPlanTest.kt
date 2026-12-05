package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import java.io.File
import org.junit.Assert.*
import org.junit.Test

// @fixture catalog/sections.json
class CatalogPlanTest {
    private val inventory = LuaValue.fromJson(File("../../../shared/fixtures/catalog/sections.json").readText()) as Map<*, *>
    private fun values(key: String) = (inventory[key] as List<*>).filterIsInstance<String>()
    private val planner = CatalogPlan(CacheWorker.Plan(mapOf("catalog" to inventory)))
    private val books = "/koreader/plugin/catalog/books"
    private fun query(path: String) = MirrorLogic.parseQuery(MirrorLogic.splitPath(path).second)

    @Test fun reconnectRetriesBackOffPersistAcrossReopenAndStopAfterFiveFailures() {
        val root = java.nio.file.Files.createTempDirectory("catalog-retry-policy").toFile()
        var time = 1000L
        try {
            for (attempt in 1..5) {
                CacheStore(root, {}, ::JdbcSql).use { store ->
                    store.own("fixture")
                    store.setMeta("run_op","full")
                    CatalogPlan.recordOutcome(store, "failed", time)
                    val status = File(root, "mirror/status.lua").apply { parentFile.mkdirs() }
                    // Accepted status snapshots omit recovery fields; SQLite remains authoritative.
                    status.writeBytes(LuaValue.encode(mapOf("engine" to "bulk", "owner" to "fixture", "left" to 50L, "op" to "full")))
                    val state = CatalogPlan.status(store)
                    val next = store.meta("catalog_retry_at")!!.toLong()
                    if(attempt==5) assertNull(state["retry_at"])
                    assertEquals(60L * (1L shl (attempt - 1)), next - time)
                    assertNull(CatalogPlan.operation("resume", state, null, false, next - 1, 0))
                    assertEquals(if (attempt < 5) "resume" else null,
                        CatalogPlan.operation("resume", state, null, false, next, 0))
                    assertEquals("resume", CatalogPlan.operation("full", state, null, true, time, 0))
                    assertTrue((state["pause_label"] as String).startsWith("Refresh paused: couldn't save your books"))
                    time = next
                }
            }
            CacheStore(root, {}, ::JdbcSql).use { store ->
                assertEquals(5L, CatalogPlan.recovery(store, false)["failures"])
                CatalogPlan.recordOutcome(store, "finished", time)
                assertEquals(0L, CatalogPlan.recovery(store, false)["failures"])
                assertNull(CatalogPlan.recovery(store, false)["pause_label"])
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun readerNoticesUseMeasuredWholeEtaAndActualLocalTimes() {
        val root=java.nio.file.Files.createTempDirectory("refresh-notice-times").toFile()
        val at=java.time.LocalDate.now().atTime(16,50).atZone(java.time.ZoneId.systemDefault()).toEpochSecond()
        try {
            CacheStore(root,{},::JdbcSql).use { store ->
                store.own("fixture");store.setMeta("run_op","full")
                CatalogPlan.recordOutcome(store,"unreachable",at-1)
                CatalogPlan.recordOutcome(store,"unreachable",at)
                val state=CatalogPlan.recovery(store,false)
                assertEquals(at+120,state["retry_at"])
                assertEquals("Refresh paused: can't reach your server. Trying again at 16:52.",CatalogPlan.display(state))
                assertEquals("Full refresh · Preparing offline library · 5000 updates saved · 87% · about 2 min left",CatalogPlan.display(mapOf("pct" to 87L,"eta_s" to 122L,"phase" to "Local indexing/publication","phase_done" to 5000)))
                assertEquals("Full refresh done at 16:50",CatalogPlan.display(mapOf("why" to "finished","at" to at)))
                val terminal=File(root,"mirror/status.lua").apply { parentFile.mkdirs() }
                terminal.writeBytes(LuaValue.encode(mapOf("engine" to "bulk","owner" to "fixture","op" to "full","left" to 0L,"why" to "failed")))
                val finishedWork=CatalogPlan.status(store)
                assertNull("no zero-delay retry loop for an already completed run",finishedWork["retry_at"])
                assertEquals("Refresh paused: can't reach your server. Try Full refresh again.",finishedWork["notice_label"])
                CatalogPlan.recordOutcome(store,"stopped",at)
                val stopped=CatalogPlan.status(store)
                assertNull(stopped["retry_at"])
                assertEquals("Refresh paused. Try Full refresh again.",stopped["notice_label"])
                assertNull(CatalogPlan.operation("resume",stopped+mapOf("left" to 50L),null,false,at+10000,0))
                CatalogPlan.recordOutcome(store,"finished",at)
                repeat(5) { CatalogPlan.recordOutcome(store,"unreachable",at) }
                assertEquals("Refresh paused: can't reach your server. Try Full refresh again.",CatalogPlan.display(CatalogPlan.recovery(store,false)))
            }
        } finally {root.deleteRecursively()}
    }

    @Test fun everyBookSheetCombinationIsCoveredAcrossEverySelector() {
        for (selector in listOf("", "libraryId", "collectionId", "smartScopeId", "author", "seriesId", "series", "ids")) {
            val base = books + if (selector.isEmpty()) "" else "?$selector=7&sort=title&buckets=1"
            val paths = planner.bookPaths(base, listOf("9"), "1,2").toSet()
            val series = selector in listOf("seriesId", "series")
            for (sort in if (series) values("series_sorts") else values("book_sorts")) {
                for (order in values("orders")) for (status in listOf("") + values("read_statuses")) {
                    for (format in if (series) listOf("") else listOf("") + values("formats")) {
                        val q = linkedMapOf("sort" to sort, "order" to order)
                        if (selector.isNotEmpty()) q[selector] = "7"
                        if (status.isNotEmpty()) q["readStatus"] = status
                        if (format.isNotEmpty()) q["format"] = format
                        assertTrue("uncovered $q", "$books?${MirrorLogic.encQuery(q)}" in paths)
                        if (!series) {
                            q["libraryId"] = "9"; q["ids"] = "1,2"
                            assertTrue("uncovered library/device combination $q", "$books?${MirrorLogic.encQuery(q)}" in paths)
                        }
                    }
                }
            }
        }
    }

    @Test fun allIndexSortAndStatusFacetsAreCovered() {
        val paths = planner.sectionPaths().toSet()
        for (section in listOf("authors", "series")) for (sort in values("section_sorts")) {
            for (filter in listOf("") + values("section_filters")) {
                val q = linkedMapOf<String, String>()
                if (sort != "name") q["sort"] = sort
                if (filter.isNotEmpty()) q["filter"] = filter
                val path = "/koreader/plugin/catalog/sections/$section" + if (q.isEmpty()) "" else "?${MirrorLogic.encQuery(q)}"
                assertTrue(path, path in paths)
            }
        }
    }

    @Test fun auditKindsSeparateTheReportedMissingShelves() {
        assertEquals("recently-added", CatalogPlan.kind("$books?sort=recently_added"))
        assertEquals("reading", CatalogPlan.kind("$books?sort=recently_read&readStatus=reading"))
        assertEquals("finished", CatalogPlan.kind("$books?readStatus=finished"))
        assertEquals("index:collections", CatalogPlan.kind("/koreader/plugin/catalog/sections/collections"))
    }
}
