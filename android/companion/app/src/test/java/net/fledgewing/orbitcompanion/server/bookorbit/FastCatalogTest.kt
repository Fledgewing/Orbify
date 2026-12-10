package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import java.io.File
import java.nio.file.Files
import org.junit.Assert.*
import org.junit.Test
import org.json.JSONObject

// @fixture catalog/bulk-refresh/catalog.json @fixture catalog/bulk-refresh/schema.sql
// @fixture catalog/bulk-refresh/preview83-equivalence.json
class FastCatalogTest {
    private val fixture = LuaValue.fromJson(File("../../../shared/fixtures/catalog/bulk-refresh/catalog.json").readText()) as Map<*, *>
    private val inventory = LuaValue.fromJson(File("../../../shared/fixtures/catalog/sections.json").readText()) as Map<*, *>
    private val base = "/koreader/plugin/catalog"
    private val books = (fixture["manifest"] as List<*>).map { it as Map<*, *> }
    private val rows = (fixture["rows"] as List<*>).map { it as Map<*, *> }
    private val sections = fixture["sections"] as Map<*, *>
    private val memberships = fixture["memberships"] as Map<*, *>
    private val ranks = fixture["ranks"] as Map<*, *>
    private fun ids(items: List<*>) = items.map { (it as Map<*, *>)["id"] as Long }
    private fun plan(op: String = "full") = CacheWorker.Plan(mapOf("op" to op, "run" to "bulk", "owner" to "reader|https://books.example/api/v1", "catalog" to inventory, "detail_template" to "$base/books/BOOK_ID?deviceId=fixture-reader&variant=original"))
    private class CatalogFailure : RuntimeException()
    private fun reply(request: String): Map<*, *> {
        val (endpoint, encoded) = MirrorLogic.splitPath(request)
        val q = MirrorLogic.parseQuery(encoded)
        val size = q["size"]?.toInt() ?: 100
        val page = q["page"]?.toInt() ?: 1
        if (endpoint.endsWith("/manifest")) {
            val start = q["cursor"]?.toInt() ?: 0
            val next = minOf(start+size, books.size)
            return mapOf("items" to books.subList(start,next), "hasNext" to (next<books.size), "nextCursor" to if (next<books.size) next.toString() else null)
        }
        if (endpoint.contains("/sections/") && !endpoint.contains("/dashboard/")) {
            val items = sections[endpoint.substringAfterLast('/')] as List<*>
            return mapOf("items" to items.drop((page-1)*size).take(size), "total" to items.size.toLong())
        }
        if (!endpoint.endsWith("/books")) return emptyMap<String,Any?>()
        var selected = rows
        for (selector in listOf("libraryId","collectionId","smartScopeId","seriesId")) q[selector]?.let {
            val set = (memberships["$selector:$it"] as List<*>).toSet()
            selected = selected.filter { row -> row["id"] in set }
        }
        q["series"]?.let { name -> selected = selected.filter { row -> row["seriesName"].toString().lowercase() == name.lowercase() } }
        q["ids"]?.let { value -> selected = selected.filter { (it["id"] as Long) in value.split(',').map(String::toLong) } }
        q["readStatus"]?.let { s -> selected = selected.filter { BulkCatalog.status(it["readStatus"]) == s } }
        val rank = ranks["${q["sort"]}:${q["order"]}"] as? List<*>
        selected = if(q["sort"]=="title") selected.sortedWith { a,b ->
            val c=a["title"].toString().compareTo(b["title"].toString())
            if(c!=0) if(q["order"]=="desc") -c else c else (a["id"] as Long).compareTo(b["id"] as Long)
        } else selected.sortedBy { if (rank != null) rank.indexOf(it["id"]) else (it["id"] as Long).toInt() }
        if(q["sort"]=="series" && q["order"]=="desc")selected=selected.reversed()
        if (q["seriesId"] != null || q["series"] != null) selected = selected.map { row ->
            val c = (fixture["secondary_context"] as Map<*, *>)["seriesId:${q["seriesId"] ?: "202"}:${row["id"]}"] as? Map<*, *>
            if (c == null) row else row.entries.associate { it.key to it.value } + c
        }.sortedBy { (it["seriesIndex"]?.toString()?.toDoubleOrNull() ?: 0.0) }
        return mapOf("items" to selected.drop((page-1)*size).take(size), "total" to selected.size.toLong())
    }
    private fun run(store: CacheStore, op: String = "full", request: (String) -> Map<*, *> = ::reply, progress: (Int)->Unit = {}) =
        FastCatalogRefresh(store, plan(op), request, {}, {false}, {1000}, progress, { println(it) }).run()

    private fun semanticCatalog(store: CacheStore): Map<String, String> {
        val db = store.db()
        val generation = store.meta("bulk_active")!!.toLong()
        // Compare every persisted catalog value, not just visible titles/counts.
        // Exclude only generation/checkpoint bookkeeping; those are run identities.
        return (BulkCatalog.tables - setOf("bulk_pages", "bulk_wire")).associateWith { table ->
            val columns = db.query("PRAGMA table_info($table)") { it.text(1)!! }.filter { it != "g" }
            val projection = columns.joinToString("||char(31)||") { "quote($it)" }
            val rows = db.query("SELECT $projection FROM $table WHERE g=?", generation) { it.text(0)!! }.sorted()
            val digest = java.security.MessageDigest.getInstance("SHA-256")
            for (row in rows) {
                val bytes = row.toByteArray(Charsets.UTF_8)
                digest.update(java.nio.ByteBuffer.allocate(4).putInt(bytes.size).array())
                digest.update(bytes)
            }
            digest.digest().joinToString("") { "%02x".format(it) }
        }
    }

    @Test fun fullRefreshMatchesPreview83EveryPersistedCatalogValue() {
        val root = Files.createTempDirectory("bulk-equivalence").toFile()
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                val result = FastCatalogRefresh(store, plan(), ::reply, {}, {false}, {1000}, {}, {}, parallelism=4).run()
                assertEquals("finished", result)
                val snapshot = semanticCatalog(store)
                // Recorded with the unmodified a8503a55 preview-83 executor on this
                // fixture; changes to the optimization must preserve every value.
                val expected = LuaValue.fromJson(File("../../../shared/fixtures/catalog/bulk-refresh/preview83-equivalence.json").readText()) as Map<*, *>
                assertEquals(expected, snapshot)
                val logs = arrayListOf<String>()
                assertEquals("finished", FastCatalogRefresh(store, plan("incremental"), ::reply, {}, {false}, {1000}, {}, logs::add, parallelism=4).run())
                assertTrue(logs.any { it.contains("unchanged verified") })
                assertEquals(expected, semanticCatalog(store))
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun responseAuditReusesOnlyACompletelyVerifiedCatalogAndRefreshesDynamicReplies() {
        val root = Files.createTempDirectory("bulk-response-audit").toFile()
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                var changed = false
                var fail = false
                var dynamicRevision = 0L
                var stop = false
                var interruptAudit = false
                val decoded = java.util.Collections.synchronizedList(arrayListOf<String>())
                fun fetch(path: String): FastCatalogRefresh.PageReply {
                    if (fail && path.contains("/books?")) { Thread.sleep(10); throw FastCatalogRefresh.FetchFailure() }
                    val response = reply(path).toMutableMap()
                    // A metadata field omitted by the manifest/version must still
                    // invalidate the optimization, even if current ranks are equal.
                    if (changed && path.contains("sort=published")) response["newMetadata"] = 7L
                    if (path.endsWith("/dashboard/discover")) response["revision"] = dynamicRevision
                    val bytes = LuaValue.encode(response)
                    return FastCatalogRefresh.PageReply(bytes.size.toLong(), digest=java.security.MessageDigest.getInstance("SHA-256").digest(bytes)) {
                        decoded.add(path); response
                    }
                }
                fun refresh(op: String) = FastCatalogRefresh(store, plan(op), ::reply, {}, {stop}, {1000}, {}, {},
                    parallelism=4, prefetch=::fetch, onWork={ state ->
                        if (interruptAudit && state["phase"]=="Response verification" && (state["phase_done"] as Int)>0) {
                            interruptAudit=false; stop=true
                        }
                    }).run()
                assertEquals("finished", refresh("full"))
                val snapshot = semanticCatalog(store)
                val active = store.meta("bulk_active")
                assertEquals(active, store.meta("bulk_wire_complete"))
                decoded.clear(); dynamicRevision=1
                assertEquals("finished", refresh("incremental"))
                assertEquals("same verified generation", active, store.meta("bulk_active"))
                assertTrue("audit must not decode catalog pages", decoded.none { it.contains("/books?") || it.contains("/manifest?") || (it.contains("/sections/") && !it.contains("/dashboard/")) })
                assertTrue("dynamic selection must be re-fetched", decoded.any { it.endsWith("/dashboard/discover") })
                assertEquals(snapshot.filterKeys { it != "bulk_replies" }, semanticCatalog(store).filterKeys { it != "bulk_replies" })
                interruptAudit=true
                assertEquals("stopped", refresh("incremental"))
                assertEquals(active, store.meta("bulk_active"))
                stop=false
                assertEquals("finished", refresh("resume"))
                fail=true
                val beforeFailure = store.meta("bulk_active")
                assertEquals("unreachable", refresh("incremental"))
                assertEquals(beforeFailure, store.meta("bulk_active"))
                fail=false
                assertEquals("finished", refresh("resume"))
                assertEquals(snapshot.filterKeys { it != "bulk_replies" }, semanticCatalog(store).filterKeys { it != "bulk_replies" })
                val beforeChanged = store.meta("bulk_active")
                decoded.clear(); changed=true
                assertEquals("finished", refresh("incremental"))
                assertNotEquals("a mismatched response must rebuild", beforeChanged, store.meta("bulk_active"))
                assertTrue(decoded.any { it.contains("sort=published") })
                assertEquals(snapshot.filterKeys { it != "bulk_replies" }, semanticCatalog(store).filterKeys { it != "bulk_replies" })
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun parallelPageFailureKeepsPublishedCatalogAndResumesWithoutOffThreadWrites() {
        val root = Files.createTempDirectory("bulk-parallel-resume").toFile()
        val owner = Thread.currentThread()
        val active = java.util.concurrent.atomic.AtomicInteger()
        val peak = java.util.concurrent.atomic.AtomicInteger()
        val fail = java.util.concurrent.atomic.AtomicBoolean(false)
        try {
            CacheStore(root, {}, { file ->
                val jdbc = JdbcSql(file)
                object : Sql by jdbc {
                    override fun exec(sql: String, vararg args: Any?) {
                        assertSame("transport must not write", owner, Thread.currentThread())
                        jdbc.exec(sql, *args)
                    }
                }
            }).use { store ->
                fun execute(op: String) = FastCatalogRefresh(store, plan(op), { request ->
                    val count = active.incrementAndGet()
                    peak.updateAndGet { maxOf(it, count) }
                    try {
                        Thread.sleep(5)
                        if ("sort=title" in request && fail.compareAndSet(true, false)) throw FastCatalogRefresh.FetchFailure()
                        reply(request)
                    } finally { active.decrementAndGet() }
                }, {}, {false}, {1000}, {}, {}, parallelism=4).run()
                assertEquals("finished", execute("full"))
                val expected = semanticCatalog(store)
                val previous = store.meta("bulk_active")
                fail.set(true)
                assertEquals("unreachable", execute("full"))
                assertEquals(previous, store.meta("bulk_active"))
                assertEquals(0, active.get())
                assertEquals("finished", execute("resume"))
                assertEquals(expected, semanticCatalog(store))
                assertTrue("independent requests must overlap", peak.get() > 1)
                assertTrue("bounded request window", peak.get() <= 4)
                assertEquals(0, active.get())
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun rawRepliesOverlapButDecodeOnlyOnTheOwnerWithinHeapReservation() {
        val root = Files.createTempDirectory("bulk-raw-window").toFile()
        val owner = Thread.currentThread()
        val active = java.util.concurrent.atomic.AtomicInteger()
        val peak = java.util.concurrent.atomic.AtomicInteger()
        val maximum = CacheWorker.MAX_BULK_BODY * (2 * 16 + 10)
        var reservation = 0L
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                fun execute(op: String) = FastCatalogRefresh(store, plan(op), { error("raw transport required") },
                    {}, {false}, {1000}, {}, {}, parallelism=16, prefetch={ request ->
                        val count = active.incrementAndGet()
                        peak.updateAndGet { maxOf(it, count) }
                        try { Thread.sleep(5) } finally { active.decrementAndGet() }
                        FastCatalogRefresh.PageReply(4096) {
                            assertSame("decode runs on owner", owner, Thread.currentThread())
                            CatalogPageDecoder.decode(request, JSONObject(reply(request)).toString())!!
                        }
                    }, memoryRoom={ growth ->
                        assertSame("heap admission runs on owner", owner, Thread.currentThread())
                        reservation = maxOf(reservation, growth)
                        growth <= maximum
                    }).run()
                assertEquals("finished", execute("full"))
                val expected = semanticCatalog(store)
                assertEquals("finished", execute("incremental"))
                assertEquals(expected, semanticCatalog(store))
                assertTrue("network must overlap", peak.get() > 1)
                assertTrue("raw responses bounded by sixteen", peak.get() <= 16)
                assertEquals(maximum, reservation)
                assertEquals(0, active.get())
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun readerInUseKeepsOneRequestInFlightAndFullSpeedReturnsAfter() {
        val root = Files.createTempDirectory("bulk-reader-busy").toFile()
        val active = java.util.concurrent.atomic.AtomicInteger()
        val peak = java.util.concurrent.atomic.AtomicInteger()
        var busy = true
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                fun execute(op: String) = FastCatalogRefresh(store, plan(op), { error("raw transport required") },
                    {}, {false}, {1000}, {}, {}, parallelism=16, prefetch={ request ->
                        val count = active.incrementAndGet()
                        peak.updateAndGet { maxOf(it, count) }
                        try { Thread.sleep(5) } finally { active.decrementAndGet() }
                        FastCatalogRefresh.PageReply(4096) { CatalogPageDecoder.decode(request, JSONObject(reply(request)).toString())!! }
                    }, readerBusy={ busy }).run()
                // Both the page pipeline (full) and response verification (incremental).
                assertEquals("finished", execute("full"))
                val expected = semanticCatalog(store)
                assertEquals("finished", execute("incremental"))
                assertEquals(expected, semanticCatalog(store))
                assertEquals("one request in flight while the reader is in use", 1, peak.get())
                CacheStore(File(root, "reference").apply { mkdirs() }, {}, ::JdbcSql).use { reference ->
                    assertEquals("finished", FastCatalogRefresh(reference, plan(), ::reply, {}, {false}, {1000}, {}, {}, parallelism=4).run())
                    assertEquals(semanticCatalog(reference), expected)
                }
                busy = false
                assertEquals("finished", execute("incremental"))
                assertTrue("full width once the reader is idle, saw ${peak.get()}", peak.get() > 1)
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun readerActivityIsFreshForAWindowAndReadsTheMarkerSparingly() {
        val root = Files.createTempDirectory("reader-active").toFile()
        try {
            val marker = File(root, "reader-active")
            var now = 1_000_000L
            val activity = ReaderActivity(marker, { now }, windowMs = 3000, recheckMs = 250)
            assertEquals(false, activity.busy())
            marker.writeText(""); marker.setLastModified(now - 1000)
            now += 100
            assertEquals("cached until the recheck interval", false, activity.busy())
            now += 200
            assertEquals(true, activity.busy())
            now += 2900
            assertEquals("stale after the window", false, activity.busy())
            marker.setLastModified(now + 60_000); now += 300
            assertEquals("a marker from the future (clock change) is not activity", false, activity.busy())
        } finally { root.deleteRecursively() }
    }

    @Test fun responseVerificationNarrowsLaterWindowsWhenTheHeapShrinks() {
        val root = Files.createTempDirectory("bulk-audit-heap").toFile()
        val active = java.util.concurrent.atomic.AtomicInteger()
        val peakAfterShrink = java.util.concurrent.atomic.AtomicInteger()
        val fetched = java.util.concurrent.atomic.AtomicInteger()
        val sinceShrink = java.util.concurrent.atomic.AtomicInteger()
        var shrunk = false
        var limit = Long.MAX_VALUE
        fun fetch(path: String): FastCatalogRefresh.PageReply {
            val count = active.incrementAndGet()
            // Up to eight requests admitted before the shrink may still start
            // late; every request after them was admitted under the new limit.
            if (shrunk && sinceShrink.incrementAndGet() > 8) peakAfterShrink.updateAndGet { maxOf(it, count) }
            try { Thread.sleep(1) } finally { active.decrementAndGet() }
            fetched.incrementAndGet()
            val bytes = LuaValue.encode(reply(path))
            return FastCatalogRefresh.PageReply(bytes.size.toLong(), digest=java.security.MessageDigest.getInstance("SHA-256").digest(bytes)) { reply(path) }
        }
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                fun refresh(op: String, logs: MutableList<String> = arrayListOf()) = FastCatalogRefresh(store, plan(op), ::reply, {}, {false}, {1000}, {}, logs::add,
                    parallelism=8, prefetch=::fetch, memoryRoom={ growth -> growth <= limit }, verifyWindow=4, onWork={ state ->
                        // After the first verification progress the heap only fits two transports.
                        if (state["phase"] == "Response verification" && (state["phase_done"] as Int) > 0 && !shrunk) {
                            shrunk = true; limit = CacheWorker.MAX_BULK_BODY * (2L * 2 + 10)
                        }
                    }).run()
                assertEquals("finished", refresh("full"))
                val active0 = store.meta("bulk_active")
                val pages = store.db().query("SELECT count(*) FROM bulk_wire WHERE g=?", active0) { it.long(0)!! }.single()
                assertTrue("fixture must outlast the requests admitted before the shrink, has $pages", pages > 16)
                val logs = arrayListOf<String>()
                assertEquals("finished", refresh("incremental", logs))
                assertTrue("heap shrink must narrow, not pause", logs.any { it.contains("unchanged verified") })
                assertEquals(active0, store.meta("bulk_active"))
                assertTrue(shrunk)
                assertTrue("later requests use at most two transports, saw ${peakAfterShrink.get()}", peakAfterShrink.get() in 1..2)
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun aSlowVerificationReplyDoesNotHoldBackTheRest() {
        // Response verification must keep every transport busy: one slow page
        // (a deep sorted offset on the server) may not stop later pages from
        // being requested. The slow reply is released only once more requests
        // than the pool is wide have started behind it.
        val root = Files.createTempDirectory("bulk-audit-slow").toFile()
        val armed = java.util.concurrent.atomic.AtomicBoolean(false)
        val slow = java.util.concurrent.atomic.AtomicReference<String?>(null)
        val behind = java.util.concurrent.atomic.AtomicInteger()
        val release = java.util.concurrent.CountDownLatch(1)
        var releasedByProgress = false
        fun fetch(path: String): FastCatalogRefresh.PageReply {
            if (armed.get()) {
                if (slow.compareAndSet(null, path)) releasedByProgress = release.await(10, java.util.concurrent.TimeUnit.SECONDS)
                else if (behind.incrementAndGet() > 4) release.countDown()
            }
            val bytes = LuaValue.encode(reply(path))
            return FastCatalogRefresh.PageReply(bytes.size.toLong(), digest=java.security.MessageDigest.getInstance("SHA-256").digest(bytes)) { reply(path) }
        }
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                val logs = arrayListOf<String>()
                fun refresh(op: String) = FastCatalogRefresh(store, plan(op), ::reply, {}, {false}, {1000}, {}, logs::add,
                    parallelism=4, prefetch=::fetch, verifyWindow=4).run()
                assertEquals("finished", refresh("full"))
                armed.set(true); logs.clear()
                assertEquals("finished", refresh("incremental"))
                assertTrue("later pages must be requested while one reply is slow", releasedByProgress)
                assertTrue(logs.joinToString("\n"), logs.any { it.contains("unchanged verified") })
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun removedScopeDuringVerificationRebuildsInsteadOfPausing() {
        val root = Files.createTempDirectory("bulk-audit-gone").toFile()
        var goneOnce = false
        fun fetch(path: String): FastCatalogRefresh.PageReply {
            // One stale page answers 404 during the audit; the rebuild then reads normally.
            if (goneOnce && path.contains("sort=published")) { goneOnce = false; throw FastCatalogRefresh.FetchFailure(0L, 404) }
            val bytes = LuaValue.encode(reply(path))
            return FastCatalogRefresh.PageReply(bytes.size.toLong(), digest=java.security.MessageDigest.getInstance("SHA-256").digest(bytes)) { reply(path) }
        }
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                val logs = arrayListOf<String>()
                fun refresh(op: String) = FastCatalogRefresh(store, plan(op), ::reply, {}, {false}, {1000}, {}, logs::add,
                    parallelism=1, prefetch=::fetch).run()
                assertEquals("finished", refresh("full"))
                val expected = semanticCatalog(store)
                val before = store.meta("bulk_active")
                goneOnce = true; logs.clear()
                assertEquals("a removed page is changed input, not an outage", "finished", refresh("incremental"))
                assertNotEquals(before, store.meta("bulk_active"))
                assertTrue(logs.joinToString("\n"), logs.none { it.contains("unchanged verified; retaining published catalog") })
                assertEquals(expected.filterKeys { it != "bulk_replies" }, semanticCatalog(store).filterKeys { it != "bulk_replies" })
                // A normal rebuild cannot seal full provenance; only Full can.
                assertEquals(null, store.meta("bulk_wire_complete"))
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun globalBucketsAreFetchedOncePerOrderAndReacquiredAfterCheckpointResume() {
        val root = Files.createTempDirectory("bulk-global-buckets").toFile()
        val calls = java.util.concurrent.atomic.AtomicInteger()
        var stopped = false
        var interrupt = true
        val n = 501
        fun book(id: Int) = mapOf("id" to id.toLong(), "title" to if(id<=250) "Alpha $id" else "Zulu $id",
            "authors" to listOf("Display author"), "formats" to listOf("epub"), "readStatus" to "unread")
        fun response(request: String): Map<*, *> {
            val (path, encoded) = MirrorLogic.splitPath(request)
            val q = MirrorLogic.parseQuery(encoded)
            if (path.endsWith("/manifest")) {
                val start = q["cursor"]?.toInt() ?: 0
                val end = minOf(n, start + 200)
                return mapOf("items" to (start+1..end).map(::book), "hasNext" to (end<n), "nextCursor" to if(end<n) end.toString() else null)
            }
            if (!path.endsWith("/books")) return mapOf("items" to emptyList<Any>(), "total" to 0L)
            val page = q["page"]!!.toInt()
            val ids = (1..n).let { if(q["order"]=="desc") it.reversed() else it.toList() }
            val body = linkedMapOf<String,Any?>("items" to ids.drop((page-1)*100).take(100).map(::book), "total" to n.toLong())
            if (q["buckets"]=="1") {
                calls.incrementAndGet()
                val author = q["sort"]=="author"
                val descending = q["order"]=="desc"
                val split = if(!author && descending) 251 else 250
                body["buckets"] = listOf(mapOf("key" to if(author) "R" else if(descending) "Z" else "A", "index" to 0L, "count" to split.toLong()),
                    mapOf("key" to if(author) "S" else if(descending) "A" else "Z", "index" to split.toLong(), "count" to (n-split).toLong()))
            }
            return body
        }
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                fun execute(op: String) = FastCatalogRefresh(store, plan(op), ::response, {}, {stopped}, {1000}, {}, {}, parallelism=4,
                    onWork={ state -> if(interrupt && state["phase"]=="Ordering sequences" && (state["phase_done"] as Int)>=800) { interrupt=false;stopped=true } }).run()
                assertEquals("stopped", execute("full"))
                assertEquals(4, calls.get())
                stopped=false
                assertEquals("finished", execute("resume"))
                assertEquals("one current bucket index per resumed ordering source", 8, calls.get())
                val generation = store.meta("bulk_active")!!.toLong()
                for (direction in listOf("asc", "desc")) {
                    val letters = store.db().query("SELECT pos,letter FROM bulk_ranks WHERE g=? AND kind='author' AND direction=? ORDER BY pos",generation,direction) { it.long(0)!! to it.text(1) }
                    assertEquals(n, letters.size)
                    for ((index,letter) in letters) assertEquals(if(index<250) "R" else "S", letter)
                }
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun unpagedSectionsReuseOneReplyAndKeepTheEstablishedProjection() {
        val root = Files.createTempDirectory("bulk-unpaged-section").toFile()
        val entries = (1..241).map { mapOf("id" to it.toString(), "title" to "Collection $it", "count" to 0L) }
        val calls = java.util.concurrent.atomic.AtomicInteger()
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                val result = run(store, request={ request ->
                    val path = MirrorLogic.splitPath(request).first
                    when {
                        path.endsWith("/manifest") -> mapOf("items" to emptyList<Any>(), "hasNext" to false)
                        path.endsWith("/sections/collections") -> { calls.incrementAndGet(); mapOf("items" to entries) }
                        else -> mapOf("items" to emptyList<Any>(), "total" to 0L)
                    }
                })
                assertEquals("finished", result)
                assertEquals("unpaged section is fetched once", 1, calls.get())
                // Reference the old executor's logical page placement, including
                // overlaps, so this optimization changes no persisted row.
                val expected = sortedMapOf<Int,Map<String,Any>>()
                for (page in 0..2) entries.forEachIndexed { index, row -> expected[page*100+index] = row }
                val g = store.meta("bulk_active")!!.toLong()
                val actual = store.db().query("SELECT pos,item FROM bulk_sections WHERE g=? AND section='collections' ORDER BY pos",g) {
                    it.long(0)!!.toInt() to (LuaValue.parse(it.bytes(1)!!) as Map<*, *>)
                }.toMap()
                assertEquals(expected, actual)
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun memoryPressurePausesBeforeAnotherFetchAndResumesTheCommittedManifest() {
        val root=Files.createTempDirectory("bulk-memory-pressure").toFile()
        var room=true
        val paths=arrayListOf<String>()
        try {
            CacheStore(root,{},::JdbcSql).use { store ->
                fun execute(op:String) = FastCatalogRefresh(store,plan(op),{ paths.add(it);reply(it) },{},{false},{1000},{},{},
                    memoryRoom={room},onWork={ if(it["phase"]=="Manifest" && (it["phase_done"] as Int)>0) room=false }).run()
                assertEquals("memory pressure",execute("full"))
                assertEquals(1,paths.size)
                assertNotNull(store.meta("bulk_stage_manifest_done"))
                assertNull(store.meta("bulk_active"))
                room=true
                assertEquals("finished",execute("resume"))
                assertEquals(1,paths.count { "/manifest" in it })
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun failedStatusPublicationCannotReportACompletedRefresh() {
        val root=Files.createTempDirectory("bulk-status-failure").toFile()
        File(root,"mirror/status.lua").mkdirs() // a deterministic rename failure
        var requests=0
        val worker=CacheWorker(root,{ _,_,_,_ -> requests++; error("must not fetch") },log={},openSql=::JdbcSql)
        try {
            try {
                worker.run(plan(),CacheWorker.Creds("https://books.example/api/v1","reader","fixture"))
                fail("unpublished progress must fail admission")
            } catch(e:IllegalStateException) { assertEquals("catalog status publication failed",e.message) }
            assertEquals(0,requests)
            assertNull(worker.store.meta("bulk_active"))
        } finally { worker.store.close();root.deleteRecursively() }
    }

    @Test fun secondaryPublicationDoesNotRescanTheOldSeriesCatalogPerGroup() {
        val root=Files.createTempDirectory("bulk-series-scans").toFile()
        var scans=0
        try {
            CacheStore(root, {}, { file ->
                val jdbc=JdbcSql(file)
                object:Sql by jdbc {
                    override fun <T> query(sql:String,vararg args:Any?,row:(Sql.Row)->T):List<T> {
                        if(sql.startsWith("SELECT item FROM bulk_sections") && sql.contains("section='series'")) scans++
                        return jdbc.query(sql,*args,row=row)
                    }
                }
            }).use { store ->
                assertEquals("finished",run(store))
                assertEquals("finished",run(store))
                assertTrue("$scans whole old-series scans", scans<=1)
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun refreshNoticeUsesPlainPhaseWordsWithoutInternalWorkCounts() {
        assertEquals("Full refresh · Saving lists · 15%",CatalogPlan.display(mapOf("phase" to "Section metadata","phase_done" to 27L,"pct" to 15L)))
        assertTrue(CatalogPlan.display(mapOf("phase" to "Finishing", "pct" to 99L)).contains("Finishing"))
    }

    @Test fun tenThousandBooksIndexAndPublishInBoundedBatches() {
        val root = Files.createTempDirectory("bulk-bounded").toFile()
        val n = 10020
        var phase = ""
        var stopped = false
        var interrupt = true
        var commits = 0
        var secondaryCommits = 0
        var secondaryChecks = 0
        var checks = 0
        var largestWindow = 0
        val states = arrayListOf<Map<String, Any?>>()
        try {
            CacheStore(root, {}, { file ->
                val jdbc = JdbcSql(file)
                object : Sql by jdbc {
                    override fun <T> query(sql: String, vararg args: Any?, row: (Sql.Row) -> T): List<T> {
                        val result = jdbc.query(sql, *args, row = row)
                        if (sql.startsWith("SELECT item FROM bulk_books")) largestWindow = maxOf(largestWindow, result.size)
                        return result
                    }
                    override fun <T> transaction(block: () -> T): T {
                        if (phase == "Local indexing/publication") commits++
                        if (phase == "Secondary series") secondaryCommits++
                        return jdbc.transaction(block)
                    }
                }
            }).use { store ->
                fun book(id: Int) = mapOf("id" to id.toLong(), "title" to "Book $id", "seriesName" to "Series $id", "seriesId" to id.toLong(),
                    "seriesIndex" to id.toString(), "readStatus" to "unread", "authors" to listOf("Author $id"), "formats" to listOf("epub"))
                fun execute(op: String) = FastCatalogRefresh(store, plan(op), { request ->
                    val (path, encoded) = MirrorLogic.splitPath(request)
                    val q = MirrorLogic.parseQuery(encoded)
                    val size = q["size"]?.toInt() ?: 100
                    val start = q["cursor"]?.toInt() ?: (((q["page"]?.toInt() ?: 1)-1)*size)
                    val end = minOf(n, start+size)
                    when {
                        path.endsWith("/manifest") -> mapOf("items" to (start+1..end).map(::book), "hasNext" to (end<n), "nextCursor" to if(end<n) end.toString() else null)
                        path.endsWith("/sections/series") -> mapOf("items" to (start+1..end).map { id -> mapOf("id" to "series:$id", "seriesId" to id.toLong(), "title" to "Series $id", "count" to 1L) }, "total" to n.toLong())
                        path.endsWith("/books") -> {
                            val selected = if(q["readStatus"] != null) emptyList() else (start+1..end).map(::book)
                            mapOf("items" to selected, "total" to if(q["readStatus"] != null) 0L else n.toLong())
                        }
                        else -> mapOf("items" to emptyList<Any>(), "total" to 0L)
                    }
                }, {}, { stopped }, { 1000 }, {}, {}, parallelism=4, dataRoom = { if(phase=="Local indexing/publication") checks++; if(phase=="Secondary series") secondaryChecks++; true }, onWork = {
                    phase = it["phase"].toString(); states.add(it)
                    if(interrupt && phase=="Local indexing/publication" && it["phase_done"]==100) { stopped=true; interrupt=false }
                }).run()
                assertEquals("stopped", execute("full"))
                assertEquals("100", store.meta("bulk_stage_derive_cursor"))
                assertNull(store.meta("bulk_active"))
                stopped=false
                val result=execute("resume")
                assertEquals("finished", result)
                assertEquals(n.toLong(), store.db().query("SELECT count(*) FROM books") { it.long(0) }.single())
                assertTrue("decoded book window $largestWindow exceeds 100", largestWindow <= 100)
                assertTrue("$commits commits: indexing must batch rows", commits < 500)
                assertTrue("$checks storage checks: never per book", checks < 500)
                assertTrue("$secondaryCommits series commits: never per book", secondaryCommits < 500)
                assertTrue("$secondaryChecks series storage checks: never per book", secondaryChecks < 500)
                assertTrue("manifest must publish committed row progress", states.any { it["phase"]=="Manifest" && (it["phase_done"] as Int)>0 })
                assertTrue("finishing must report completed work", states.any { it["phase"]=="Finishing" && (it["phase_done"] as Int)>0 })
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun measuredStageEstimateExcludesReadingPauseAndDoesNotEstimateWholeRunFromPercent() {
        val root = Files.createTempDirectory("bulk-stage-throughput").toFile()
        var clock = 0L
        val stages = arrayListOf<Map<String, Any?>>()
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                val executor = FastCatalogRefresh(store, plan(), ::reply,
                    { clock += 60000 }, { false }, { 1000 }, {}, {},
                    clock = { clock.also { clock += 500 } }, onWork = stages::add)
                assertEquals("finished", executor.run())
                val local = stages.filter { it["phase"] == "Local indexing/publication" && it["phase_total"] != null }
                assertTrue(local.size >= 2)
                val measured = local.first { (it["phase_done"] as Int) >= 3 && it["phase_eta_s"] != null }
                assertTrue("reading time must not inflate throughput ETA", (measured["phase_eta_s"] as Long) < 60)
                assertNull(local.first()["phase_eta_s"])
                val secondary = stages.filter { it["phase"] == "Secondary series" }
                assertTrue(secondary.size > 2)
                val last = secondary.last()
                assertEquals(last["phase_total"], last["phase_done"])
                assertTrue("a cold run has no invented future cost",stages.all { it["eta_s"]==null })
                stages.clear()
                assertEquals("finished",FastCatalogRefresh(store,plan(),::reply,{clock+=60000},{false},{1000},{},{},clock={clock.also {clock+=500}},onWork=stages::add).run())
                val forecast=stages.first { it["phase"]=="Local indexing/publication" && it["eta_s"]!=null }
                assertTrue((forecast["eta_s"] as Long)>=(forecast["phase_eta_s"] as Long))
                val measuredFinish=store.meta("bulk_timing_Finishing")
                assertTrue(measuredFinish!!.toLong()>0)
                assertEquals("finished",FastCatalogRefresh(store,plan("resume"),::reply,{},{false},{1000},{},{},clock={0}).run())
                assertEquals("partial/resumed work cannot overwrite full-run timing",measuredFinish,store.meta("bulk_timing_Finishing"))
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun refreshLogsStartEachPhaseAndFinish() {
        val root = Files.createTempDirectory("bulk-observable").toFile()
        try {
            CacheStore(root, {}, ::JdbcSql).use { store ->
                val logs = arrayListOf<String>()
                assertEquals("finished", FastCatalogRefresh(store, plan(), ::reply, {}, { false }, { 1000 }, {}, logs::add).run())
                assertTrue(logs.any { it.startsWith("bulk: start") })
                assertTrue(logs.any { it.startsWith("bulk: manifest requests=") })
                assertTrue(logs.any { it.startsWith("bulk: finish result=finished") })
            }
        } finally { root.deleteRecursively() }
    }

    @Test fun workerReplacesCrawlStatusWithFreshZeroBeforeFetchingAndReportsBulkCompletion() {
        val root = Files.createTempDirectory("bulk-fresh-status").toFile()
        val status = File(root, "mirror/status.lua").apply {
            parentFile!!.mkdirs()
            writeBytes(LuaValue.encode(mapOf("run" to "old", "done" to 85L, "left" to 15L, "at" to 1L, "bytes" to 3032748032L)))
        }
        val logs = arrayListOf<String>()
        val progress = arrayListOf<Long?>()
        val labels = arrayListOf<String>()
        var requests = 0
        fun state() = LuaValue.parse(status.readBytes()) as Map<*, *>
        val worker = CacheWorker(root, { url, _, _, _ ->
            if (requests++ == 0) {
                assertEquals("bulk", state()["engine"])
                assertEquals("bulk", state()["run"])
                assertEquals(0L, state()["pct"])
                assertEquals(0L, state()["done"])
                assertTrue((state()["bytes"] as Long) < 1024 * 1024)
                assertTrue((state()["beat"] as Long) > 1L)
            }
            CacheWorker.Reply(200, JSONObject(reply(url.substringAfter("/api/v1"))).toString().toByteArray())
        }, now = { 2000L }, log = logs::add, openSql = ::JdbcSql, onProgress = progress::add, onStatus = { state -> labels.add(state["notice_label"] as String) })
        try {
            assertEquals("finished", worker.run(plan(), CacheWorker.Creds("https://books.example/api/v1", "reader", "key")))
            assertTrue(requests > 0)
            assertTrue(labels.last().startsWith("Full refresh done at "))
            assertEquals(labels.last(),LuaValue.utf8(state()["notice_label"] as String))
            assertTrue(labels.any { it.contains("Finishing") })
            assertTrue(labels.none { it.contains("indexing/publication") })
            assertNull(state()["eta_s"])
            assertEquals("Finishing", state()["phase"])
            assertEquals(0L, progress.first())
            assertTrue(progress.filterNotNull().any { it in 1L..99L })
            assertEquals(100L, state()["pct"])
            assertEquals(0L, state()["left"])
            assertEquals(2000L, state()["at"])
            assertTrue(logs.any { it.startsWith("bulk: start op=full") })
            assertTrue(logs.any { it.startsWith("bulk: manifest requests=") })
            assertTrue(logs.any { it.startsWith("bulk: finish result=finished") })
        } finally { worker.store.close(); root.deleteRecursively() }
    }

    @Test fun storageRetirementJoinsARunningMirrorTransaction() = nestedMirrorWrite(true)
    @Test fun patchJoinsARunningMirrorTransaction() = nestedMirrorWrite(false)

    private fun nestedMirrorWrite(retire: Boolean) {
        val root = Files.createTempDirectory("bulk-nested-writes").toFile()
        lateinit var worker: CacheWorker
        var nested = false
        val creds = CacheWorker.Creds("https://books.example/api/v1", "reader", "key")
        worker = CacheWorker(root, { url, _, _, _ ->
            CacheWorker.Reply(200, JSONObject(reply(url.substringAfter("/api/v1"))).toString().toByteArray())
        }, log = {}, openSql = { file ->
            val jdbc = JdbcSql(file)
            object : Sql by jdbc {
                override fun exec(sql: String, vararg args: Any?) {
                    jdbc.exec(sql, *args)
                    // Re-enter the public helpers while a mirror page is landing.
                    if (!nested && sql.startsWith("INSERT OR REPLACE INTO bulk_books")) {
                        nested = true
                        worker.store.setMeta("bulk_active", 1L)
                        if (retire) worker.storage(CacheWorker.StorageAsk("during mirror", null, null, false))
                        else {
                            worker.patch(1L, mapOf("rating" to 4L), true, false)
                            assertEquals(4L, (worker.store.bookItem(1L) as Map<*, *>)["rating"])
                        }
                    }
                }
            }
        })
        try {
            worker.store.own(plan().owner)
            worker.store.putWindow("legacy", "books", null, 0, mapOf("items" to books, "total" to books.size), 1L)
            worker.store.db().exec("INSERT INTO jobs VALUES ('page','legacy',0,0)")
            assertTrue(worker.store.db().query("SELECT 1 FROM lists") { true }.isNotEmpty())
            assertEquals("finished", worker.run(plan(), creds))
            assertTrue(nested)
            for (table in listOf("lists", "list_items", "jobs"))
                assertTrue("legacy $table retired", worker.store.db().query("SELECT 1 FROM $table") { true }.isEmpty())
            val summary = LuaValue.parse(File(root, "mirror/summary.lua").readBytes()) as Map<*, *>
            assertEquals("finished", summary["why"])
        } finally { worker.store.close(); root.deleteRecursively() }
    }

    @Test fun failedRunWritesSummaryAndResumeKeepsSavedProgressAndPages() {
        val root = Files.createTempDirectory("bulk-failed-summary").toFile()
        val creds = CacheWorker.Creds("https://books.example/api/v1", "reader", "key")
        var fail = false
        val requested = arrayListOf<String>()
        val progress = arrayListOf<Long?>()
        val worker = CacheWorker(root, { url, _, _, _ ->
            val path = url.substringAfter("/api/v1")
            requested.add(path)
            CacheWorker.Reply(200, JSONObject(reply(path)).toString().toByteArray())
        }, log = {}, openSql = ::JdbcSql, onProgress = progress::add,
            checkpoint = { if (fail) { fail = false; error("injected storage failure") } })
        fun state(name: String) = LuaValue.parse(File(root, "mirror/$name.lua").readBytes()) as Map<*, *>
        try {
            var stop = false
            assertEquals("incomplete coverage", FastCatalogRefresh(worker.store, plan(), ::reply,
                { if (stop) throw CatalogFailure() }, { false }, { 1000 }, { if (it == 15) { assertEquals("15", worker.store.meta("bulk_stage_pct")); stop = true } }, {}).run())
            assertEquals("15", worker.store.meta("bulk_stage_pct"))
            fail = true
            try {
                worker.run(plan("resume"), creds)
                throw AssertionError("expected failure")
            } catch (_: IllegalStateException) { }
            assertEquals("failed", state("summary")["why"])
            val saved = state("summary")["status"] as Map<*, *>
            assertEquals(15L, saved["done"])
            assertEquals(85L, saved["left"])
            progress.clear()
            assertEquals("finished", worker.run(plan("resume"), creds))
            assertEquals(15L, progress.first())
            assertTrue(requested.none { "/manifest" in it })
            assertEquals(100L, state("status")["done"])
        } finally { worker.store.close(); root.deleteRecursively() }
    }

    @Test fun failedDatabaseSessionStillRepliesAndIsReopenedOnRetry() {
        val root = Files.createTempDirectory("bulk-broken-session").toFile()
        var broken = false
        var opens = 0
        val worker = CacheWorker(root, { url, _, _, _ ->
            CacheWorker.Reply(200, JSONObject(reply(url.substringAfter("/api/v1"))).toString().toByteArray())
        }, log = {}, openSql = { file ->
            opens++
            val jdbc = JdbcSql(file)
            object : Sql by jdbc {
                override fun <T> query(sql: String, vararg args: Any?, row: (Sql.Row) -> T): List<T> {
                    check(!broken) { "broken SQLite session" }
                    return jdbc.query(sql, *args, row = row)
                }
                override fun close() { jdbc.close(); broken = false }
            }
        })
        try {
            worker.store.db()
            File(root, "mirror/status.lua").apply {
                parentFile!!.mkdirs()
                writeBytes(LuaValue.encode(mapOf("engine" to "bulk", "op" to "full", "done" to 15L, "total" to 100L, "left" to 85L)))
            }
            broken = true
            try {
                worker.run(plan("resume"), CacheWorker.Creds("https://books.example/api/v1", "reader", "key"))
                throw AssertionError("expected broken session")
            } catch (e: IllegalStateException) { assertEquals("broken SQLite session", e.message) }
            val summary = LuaValue.parse(File(root, "mirror/summary.lua").readBytes()) as Map<*, *>
            assertEquals("failed", summary["why"])
            assertEquals(15L, (summary["status"] as Map<*, *>)["done"])
            assertEquals("finished", worker.run(plan("resume"), CacheWorker.Creds("https://books.example/api/v1", "reader", "key")))
            assertEquals(2, opens)
        } finally { worker.store.close(); root.deleteRecursively() }
    }

    @Test fun schemaMatchesThePluginFixture() {
        assertEquals(BulkCatalog.schema,File("../../../shared/fixtures/catalog/bulk-refresh/schema.sql").readLines().filter(String::isNotBlank).map {it.removeSuffix(";")})
    }
    @Test fun offlineWindowsUseCanonicalBooksAndContextualSeries() {
        val root = Files.createTempDirectory("bulk-catalog").toFile()
        CacheStore(root, {}, ::JdbcSql).use { store ->
            val requests = ArrayList<String>()
            val progress = ArrayList<Int>()
            assertEquals("finished", run(store, request = { requests.add(it); reply(it) }, progress = progress::add))
            assertEquals(progress.sorted(), progress)
            assertEquals(100, progress.last())
            assertTrue(requests.none { Regex("/books/[0-9]+").containsMatchIn(it) })
            assertTrue(requests.filter { "/manifest?" in it }.all {
                val q = MirrorLogic.parseQuery(MirrorLogic.splitPath(it).second)
                q["deviceId"] == "fixture-reader" && q["variant"] == "original"
            })
            assertEquals(1, requests.count { "seriesId=" in it })
            assertEquals(1, requests.count { "series=" in it })
            for (value in fixture["windows"] as List<*>) {
                val w = value as Map<*, *>
                val identity = "$base/books?${w["query"]}"
                assertEquals(identity, w["ids"], ids(store.window(identity,1,100,null)!!["items"] as List<*>))
                val expected = w["ids"] as List<*>
                for (offset in 0..expected.size+1) for (size in listOf(1,3,100)) {
                    assertEquals("$identity offset=$offset size=$size", expected.drop(offset).take(size), ids(store.window(identity,null,size,offset)!!["items"] as List<*>))
                }
            }
            assertEquals("2", (store.bookItem(2) as Map<*, *>)["seriesIndex"])
            assertFalse(store.hasDetail(2))
            val before = requests.size
            assertEquals("finished", run(store, "incremental", { requests.add(it); reply(it) }))
            assertEquals("unchanged series makes no requests", 0, requests.drop(before).count { "seriesId=" in it || "series=" in it })
            assertEquals(listOf(1L,3L,4L,5L,6L,7L,8L,2L),ids(store.window("$base/books?series=Shared%20name&sort=series&order=asc",1,100,null)!!["items"] as List<*>))
            assertEquals(8L, store.db().query("SELECT count(*) FROM bulk_books") { it.long(0) }.single())
        }
        root.deleteRecursively()
    }
    @Test fun generationRollKeepsLazyAuthorMetadataAndCheckedDiscover() {
        val root=Files.createTempDirectory("bulk-heads").toFile()
        CacheStore(root,{},::JdbcSql).use {store->
            fun withPick(id:Long):(String)->Map<*,*> = {request ->
                val body=reply(request)
                if(MirrorLogic.splitPath(request).first.endsWith("/dashboard")) body+mapOf("discover" to listOf(mapOf("id" to id))) else body
            }
            assertEquals("finished",run(store,request=withPick(1)))
            val identity=MirrorLogic.listWindow("$base/books?author=Author%20B&sort=title")!!.identity
            BulkCatalog.saveObservedWindow(store,identity,mapOf("authorSummary" to mapOf("name" to "Author B","biography" to "Saved bio"),"items" to emptyList<Any>()),1000)
            assertEquals("finished",run(store,"incremental",withPick(2)))
            assertEquals("Saved bio",(store.window(identity,1,100,null)!!["authorSummary"] as Map<*,*>)["biography"])
            val request="$base/dashboard"
            val key=MirrorLogic.key(plan().owner,plan().owner.substringAfter('|'),request)
            fun pick()=(((store.read(key,request,null)!!.body as Map<*,*>)["discover"] as List<*>).first() as Map<*,*>)["id"]
            assertEquals(1L,pick())
            assertEquals("finished",run(store,request=withPick(3)))
            assertEquals(3L,pick())
            assertEquals("Saved bio",(store.window(identity,1,100,null)!!["authorSummary"] as Map<*,*>)["biography"])
        }
        root.deleteRecursively()
    }

    @Test fun bulkWorkerCountsCoversAndKeepsProtectedDataAtTheSharedLimit() {
        for(protected in listOf(false,true)) {
            val root=Files.createTempDirectory("bulk-budget").toFile()
            val covers=File(root,"covers").apply {mkdirs()}
            val cover=File(covers,"999_1.jpg").apply {writeBytes(ByteArray(2_000_000))}
            var requests=0
            val worker=CacheWorker(root,{url,_,sink,_->
                assertNull(sink);requests++
                CacheWorker.Reply(200,JSONObject(reply(url.substringAfter("/api/v1"))).toString().toByteArray())
            },log={},openSql=::JdbcSql)
            try {
                val m=plan().m+mapOf("limit" to 1_000_000L,"cover_dir" to covers.path,"seed_details" to if(protected)listOf(999L) else emptyList<Long>())
                val result=worker.run(CacheWorker.Plan(m),CacheWorker.Creds("https://books.example/api/v1","reader","key"))
                if(protected) {
                    assertEquals("storage limit",result);assertEquals(0,requests);assertTrue(cover.isFile)
                    assertNull(worker.store.meta("bulk_active"))
                } else {
                    assertEquals("finished",result);assertFalse(cover.exists())
                    assertTrue(worker.storageItems(covers.path,false).sumOf {it.bytes}<=1_000_000L)
                }
            } finally {worker.store.close();root.deleteRecursively()}
        }
    }

    @Test fun fullDeviceStorageWithoutALimitPausesAndKeepsTheSavedCatalog() {
        val root=Files.createTempDirectory("bulk-device-full").toFile()
        var free=Long.MAX_VALUE
        var requests=0
        val worker=CacheWorker(root,{url,_,_,_->
            requests++
            CacheWorker.Reply(200,JSONObject(reply(url.substringAfter("/api/v1"))).toString().toByteArray())
        },log={},openSql=::JdbcSql,freeBytes={free})
        val creds=CacheWorker.Creds("https://books.example/api/v1","reader","key")
        fun saved()=worker.store.db().query("SELECT id FROM bulk_books ORDER BY id") { it.long(0) }
        try {
            assertEquals("finished",worker.run(plan(),creds))
            val before=saved()
            assertTrue(before.isNotEmpty())
            // No storage limit is set; the device itself has no room left.
            free=0L;requests=0
            assertEquals("storage limit",worker.run(plan(),creds))
            assertEquals(0,requests)
            assertEquals(before,saved())
            val status=CatalogPlan.status(worker.store)
            assertEquals("Refresh paused: storage is full. Try Full refresh again.",status["pause_label"])
            assertEquals(status["pause_label"],status["notice_label"])
        } finally {worker.store.close();root.deleteRecursively()}
    }

    @Test fun contextualSeriesTiesUseTheServerTitleRank() {
        val root=Files.createTempDirectory("bulk-title-ties").toFile()
        CacheStore(root,{},::JdbcSql).use {store->
            assertEquals("finished",run(store,request={request->
                val body=reply(request)
                val items=(body["items"] as? List<*>)?.map { value->
                    val row=value as Map<*,*>
                    if(row["id"]==3L)row+mapOf("seriesIndex" to "1") else row
                }
                val q=MirrorLogic.parseQuery(MirrorLogic.splitPath(request).second)
                val order=listOf(3L,1L,2L,4L,5L,6L,7L,8L)
                if(items==null)body else body+mapOf("items" to if(q["sort"]=="title"&&q["order"]=="asc")items.sortedBy {order.indexOf(it["id"])} else items)
            }))
            // Server collation ranks Book 03 before Book 01. Equal series indexes
            // must use that rank rather than SQLite's text comparison.
            assertEquals(listOf(3L,1L,2L,4L),ids(store.window("$base/books?seriesId=101&sort=series&order=asc",1,100,null)!!["items"] as List<*>))
        }
        root.deleteRecursively()
    }

    private fun expectedOrder(q: Map<String,String>, candidates: Set<Long>): List<Long> {
        val sort=q["sort"] ?: "recently_added"
        val dir=q["order"] ?: if(sort.startsWith("recently_")) "desc" else "asc"
        val rank=ranks["$sort:$dir"] as? List<*>
        if(rank!=null)return rank.filterIsInstance<Long>().filter {it in candidates}
        fun cmp(a:Any?,b:Any?,descending:Boolean=true):Int {
            if(a==null || b==null)return if(a==b)0 else if(a==null)1 else -1
            val c=if(a is Number && b is Number)a.toLong().compareTo(b.toLong()) else a.toString().compareTo(b.toString())
            return if(descending && dir=="desc")-c else c
        }
        fun book(id:Long):Map<*,*> {
            val row=rows.single {it["id"]==id}
            val sid=q["seriesId"]
            val key=if(sid!=null)"seriesId:$sid:$id" else if(q["series"]!=null)"seriesId:202:$id" else ""
            val c=(fixture["secondary_context"] as Map<*,*>)[key] as? Map<*,*>
            return if(c!=null && q["smartScopeId"]==null)row+c else row
        }
        return candidates.sortedWith {a,b->
            val x=book(a);val y=book(b)
            var result=0
            when(sort) {
                "title"->result=cmp(x["title"],y["title"])
                "series"->{
                    val scoped=q["smartScopeId"]==null && (q["seriesId"]!=null || q["series"]!=null)
                    if(!scoped)result=cmp(x["seriesName"],y["seriesName"])
                    val ix=BulkCatalog.indexParts(x["seriesIndex"]);val iy=BulkCatalog.indexParts(y["seriesIndex"])
                    for(i in ix.indices)if(result==0)result=cmp(ix[i],iy[i])
                    if(result==0 && scoped)result=cmp(x["title"],y["title"],false)
                }
                "recently_added","recently_updated"->result=cmp(x[if(sort=="recently_added")"addedAt" else "updatedAt"],y[if(sort=="recently_added")"addedAt" else "updatedAt"])
            }
            if(result==0)a.compareTo(b) else result
        }
    }

    @Test fun everyFiniteIdentityAndLaterWindowWorksOffline() {
        val root=Files.createTempDirectory("bulk-coverage").toFile()
        CacheStore(root,{},::JdbcSql).use {store->
            assertEquals("finished",run(store))
            val planner=CatalogPlan(plan())
            val selectors=listOf("", "libraryId=1", "collectionId=7", "smartScopeId=9", "author=Author%20B", "seriesId=202", "series=Shared%20name", "ids=2,6,8")
            var checked=0
            for(selector in selectors) for(identity in planner.bookPaths("$base/books?$selector",listOf("1"),"2,6,8")) {
                val q=MirrorLogic.parseQuery(MirrorLogic.splitPath(identity).second)
                val all=store.window(identity,1,100,null)
                assertNotNull(identity,all)
                val got=ids(all!!["items"] as List<*>)
                val expectedSet=rows.filter {row->
                    val id=row["id"] as Long
                    if(q["smartScopeId"]!=null) id in (memberships["smartScopeId:${q["smartScopeId"]}"] as List<*>)
                    else {
                        listOf("libraryId","collectionId","seriesId").all {key->q[key]==null || id in (memberships["$key:${q[key]}"] as List<*>)} &&
                        (q["author"]==null || q["author"] in (row["authors"] as List<*>)) &&
                        (q["readStatus"]==null || BulkCatalog.status(row["readStatus"])==q["readStatus"]) &&
                        (q["format"]==null || q["format"] in (row["formats"] as List<*>)) &&
                        (q["ids"]==null || id in q["ids"]!!.split(',').map(String::toLong))
                    }
                }.map {it["id"] as Long}.toSet()
                assertEquals(identity,expectedSet,got.toSet())
                assertEquals("order $identity",expectedOrder(q,expectedSet),got)
                assertEquals("no duplicated memberships $identity",got.size,got.toSet().size)
                val later=store.window(identity,null,3,2)!!
                assertEquals("later window $identity",got.drop(2).take(3),ids(later["items"] as List<*>))
                if(q["buckets"]=="1" && q["sort"] in setOf("title","author")) {
                    val buckets=all["buckets"] as List<*>
                    assertEquals(identity,got.size.toLong(),buckets.sumOf {((it as Map<*,*>)["count"] as Long)})
                }
                checked++
            }
            assertTrue("coverage enumerated $checked identities",checked>10000)
            for(identity in planner.sectionPaths()) assertNotNull(identity,store.window(identity,1,3,null))
            println("BULK offline coverage: $checked identities plus index variants, no transport attached")
        }
        root.deleteRecursively()
    }

    @Test fun interruptedStagingKeepsPublishedGenerationAndResumesWithoutDetails() {
        val root = Files.createTempDirectory("bulk-resume").toFile()
        CacheStore(root, {}, ::JdbcSql).use { store ->
            assertEquals("finished", run(store))
            val published = store.meta("bulk_active")
            assertEquals("incomplete coverage", run(store, request = { if (it.contains("recently_added")) throw CatalogFailure() else reply(it) }))
            assertEquals(published, store.meta("bulk_active"))
            assertNotNull(store.window("$base/books?sort=title",1,100,null))
            val resumed = ArrayList<String>()
            assertEquals("finished",run(store,"resume",{ resumed.add(it); reply(it) }))
            assertTrue(resumed.none { "/manifest" in it || "/sections/authors" in it })
        }
        root.deleteRecursively()
    }
    @Test fun metadataAndStatusChangesStayLazyAndOnlyAffectedSecondarySeriesAreReconciled() {
        val root=Files.createTempDirectory("bulk-changes").toFile()
        CacheStore(root,{},::JdbcSql).use {store->
            assertEquals("finished",run(store))
            store.putDetail(2,mapOf("id" to 2L,"description" to "Previously opened"),1000)
            val asked=ArrayList<String>()
            assertEquals("finished",run(store,"incremental",{path->
                asked.add(path)
                val body=reply(path).toMutableMap()
                val items=body["items"] as? List<*>
                if(items!=null && !path.contains("/sections/")) body["items"]=items.map {value->
                    val b=value as Map<*,*>
                    if(b["id"]==2L) b.entries.associate {it.key to it.value}+mapOf("title" to "Changed title","readStatus" to "reading","updatedAt" to "2026-02-01") else b
                }
                body
            }))
            assertNull("changed metadata invalidates details without fetching",store.detail(2))
            assertEquals("Changed title",(store.bookItem(2) as Map<*,*>)["title"])
            assertEquals(1,asked.count {"seriesId=" in it})
            assertTrue(asked.filter {"seriesId=" in it}.all {"seriesId=202" in it})
            assertTrue(store.patch(2,mapOf("readStatus" to "read"),false)>0)
            assertEquals("read",(store.bookItem(2) as Map<*,*>)["readStatus"])
            val cached=store.read("","$base/books/2","$base/books/${MirrorLogic.SENTINEL}")!!
            assertEquals("Changed title",(cached.body as Map<*,*>)["title"])
            assertTrue(cached.stale)
        }
        root.deleteRecursively()
    }
    @Test fun serverRestartDiscardsOnlyStagedEnumeration() {
        val root=Files.createTempDirectory("bulk-restart").toFile()
        CacheStore(root,{},::JdbcSql).use {store->
            assertEquals("finished",run(store))
            val old=store.meta("bulk_active")
            var first=true
            assertEquals("finished",run(store,request={path->
                if(first && "/manifest" in path) {first=false;assertEquals(old,store.meta("bulk_active"));mapOf("restartRequired" to true)} else reply(path)
            }))
            assertEquals(8L,store.db().query("SELECT count(*) FROM books"){it.long(0)}.single())
        }
        root.deleteRecursively()
    }

    @Test fun repeatedCursorCannotPublishOrDeleteBooks() {
        val root = Files.createTempDirectory("bulk-cursor").toFile()
        CacheStore(root, {}, ::JdbcSql).use { store ->
            assertEquals("finished",run(store))
            val published = store.meta("bulk_active")
            assertEquals("incomplete coverage",run(store,request={ if (it.contains("/manifest")) mapOf("items" to books,"hasNext" to true,"nextCursor" to "same") else reply(it) }))
            assertEquals(published,store.meta("bulk_active"))
        }
        root.deleteRecursively()
    }    @Test fun neutralPlanUsesTheExistingBulkRunnerAndLeavesOfflineDisplayWindows() {
        val root=Files.createTempDirectory("neutral-catalog-run").toFile()
        val owner="login:opaque-catalog"
        val server="https://library.example/api/v1"
        var requests=0;var online=true
        val worker=CacheWorker(root,{url,_,_,_->
            check(online) { "render attempted HTTP" };requests++
            CacheWorker.Reply(200,JSONObject(reply(url.removePrefix(server))).toString().toByteArray())
        },log={},openSql=::JdbcSql)
        try {
            val plan=CatalogPlan.create(owner,"full",emptyList(),false,File(root,"covers").path,null,true,server=server)
            assertEquals("finished",worker.run(plan,CacheWorker.Creds(server,"fixture","fixture-key")))
            assertEquals(owner,worker.store.meta("owner"));assertEquals(server,worker.store.meta("catalog_server"))
            online=false;val before=requests
            val request=String(LuaValue.encode(mapOf("op" to "connector.catalog","view" to "books","selection" to mapOf("sort" to "title","direction" to "asc"),"offset" to 0L,"limit" to 2L,"bytes" to 16384L)),Charsets.ISO_8859_1)
            LibraryReadModel(worker.store,log={}).publish(owner,listOf(request))
            val encoded=worker.store.db().query("SELECT body FROM library_views WHERE owner=? AND request=?",owner,LuaValue.utf8(request)) { it.bytes(0)!! }.single()
            val snapshot=LuaValue.parse(encoded) as Map<*,*>
            assertEquals(2,(snapshot["items"] as List<*>).size);assertTrue(encoded.size<=16384)
            assertEquals(before,requests)
            assertEquals(false,CatalogPlan.status(worker.store)["running"]==true)
        } finally { worker.store.close();root.deleteRecursively() }
    }
    @Test fun changingOwnerAtABulkBoundaryCannotLandOldRowsInTheNewAccount() {
        val root=Files.createTempDirectory("catalog-owner-boundary").toFile()
        var requests=0;var switched=false;var requestsAtSwitch=0
        val worker=CacheWorker(root,{url,_,_,_->
            requests++;CacheWorker.Reply(200,JSONObject(reply(url.substringAfter("/api/v1"))).toString().toByteArray())
        },log={},openSql=::JdbcSql)
        try {
            assertEquals("stopped",worker.run(plan(),CacheWorker.Creds("https://library.example/api/v1","fixture","fixture-key")) {
                if(!switched && worker.store.meta("bulk_active")!=null) {
                    switched=true;requestsAtSwitch=requests;worker.store.own("later-account")
                }
            })
            assertTrue(switched);assertEquals(requestsAtSwitch,requests)
            assertEquals("later-account",worker.store.meta("owner"))
            assertEquals(0L,worker.store.db().query("SELECT count(*) FROM bulk_books") { it.long(0)!! }.single())
            assertNull(CatalogPlan.status(worker.store)["done"])
        } finally { worker.store.close();root.deleteRecursively() }
    }

    @Test fun lastCompleteSeriesSurvivesRepeatedPartialRefreshAndBulkPreviewStaysDisabled() {
        val root=Files.createTempDirectory("series-coverage").toFile()
        try { CacheStore(root,{},::JdbcSql).use { store ->
            val owner=plan().owner
            store.own(owner)
            assertEquals("finished",run(store))
            val key=BookOrbitLibrary.key(owner,"series",202L)
            val projection=BookOrbitProjection(store)
            val before=projection.project(owner,mapOf("op" to "series","key" to key,"limit" to 8))
            assertTrue((before["total"] as Int)>0)
            val complete=store.meta("bulk_complete")
            repeat(2) { attempt ->
                assertEquals("incomplete coverage",run(store,request={ path ->
                    if("seriesId=202" in path && store.meta("bulk_active")!=complete) throw CatalogFailure()
                    val response=reply(path)
                    if("/manifest" in path) response+mapOf("items" to (response["items"] as List<*>).map { (it as Map<*,*>)+mapOf("updatedAt" to "2026-02-0${attempt+1}T00:00:00Z") }) else response
                }))
                assertEquals(complete,store.meta("bulk_complete"))
                val view=projection.project(owner,mapOf("op" to "series","key" to key,"limit" to 8))
                assertEquals(before["total"],view["total"]);assertEquals(true,view["membership_incomplete"])
                assertEquals("incomplete",projection.project(owner,mapOf("op" to "series.preview","key" to key))["error"])
            }
        } } finally { root.deleteRecursively() }
    }

    @Test fun seriesPreviewIsSavedBoundedAndTokenChangesWhenASelectedBookIsQueued() {
        val root=Files.createTempDirectory("series-preview").toFile()
        try { CacheStore(root,{},::JdbcSql).use { store ->
            val owner=plan().owner;store.own(owner);assertEquals("finished",run(store))
            File(root,"copies/ask.lua").apply { parentFile.mkdirs();writeBytes(LuaValue.encode(mapOf("owner" to owner,"books" to emptyList<Any>()))) }
            val request=mapOf("op" to "series.preview","key" to BookOrbitLibrary.key(owner,"series",202L),"count" to 10,"start_key" to BookOrbitLibrary.key(owner,"book",8L))
            val projection=BookOrbitProjection(store)
            val preview=projection.project(owner,request)
            val items=preview["items"] as List<*>
            assertTrue(items.isNotEmpty());assertTrue(items.size<=10);assertTrue(LuaValue.encode(preview).size<=16384)
            assertEquals(preview["token"],projection.project(owner,request)["token"])
            CatalogTransfers(root).start(owner,mapOf("key" to (items[0] as Map<*,*>)["key"]))
            assertNotEquals(preview["token"],projection.project(owner,request)["token"])
        } } finally { root.deleteRecursively() }
    }

}
