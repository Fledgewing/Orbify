package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import java.io.File

/** The companion bulk executor calls this synchronously. Each page + cursor commits together;
 * networking, yielding and JSON decoding happen outside writer transactions. */
class FastCatalogRefresh(
    private val store: CacheStore,
    private val plan: CacheWorker.Plan,
    private val fetch: (String) -> Map<*, *>,
    private val idle: () -> Unit,
    private val stopped: () -> Boolean,
    private val stamp: () -> Long,
    private val progress: (Int) -> Unit,
    private val log: (String) -> Unit,
    private val clock: () -> Long = { System.nanoTime() / 1_000_000 },
    private val dataRoom: (Long) -> Boolean = { growth ->
        plan.limit?.let { store.fileBytes() + growth <= it } ?: true
    },
    private val onWork: (Map<String, Any?>) -> Unit = {},
    private val parallelism: Int = 1,
    private val threadFactory: (Runnable) -> Thread = { task ->
        Thread(task, "catalog-fetch").apply { isDaemon = true; priority = Thread.MIN_PRIORITY }
    },
    private val prefetch: ((String) -> PageReply)? = null,
    private val memoryRoom: (Long) -> Boolean = { growth ->
        val runtime = Runtime.getRuntime()
        runtime.maxMemory() - (runtime.totalMemory() - runtime.freeMemory()) >= growth + 8L * 1024 * 1024
    },
    /** Fingerprints compared per admission window (heap is re-checked per window). */
    private val verifyWindow: Int = 128,
    /** The reader is being used: keep one request in flight (see [ReaderActivity]). */
    private val readerBusy: () -> Boolean = { false },
) {
    private val db get() = store.db()
    private val base = "/koreader/plugin/catalog"
    private var generation = 0L
    private var freshStage = false
    private var requests = 0L
    /** Network tasks retain bounded raw bytes; the owner decodes one page at a
     * time outside SQLite transactions. The fallback supports model-only tests. */
    class PageReply(val bytes: Long, val storageBytes: Long = bytes, val digest: ByteArray? = null, val decode: () -> Map<*, *>)
    private val wire = ArrayList<Pair<String, ByteArray>>()
    private fun recordWire(path: String, reply: PageReply): PageReply {
        if (path in replyPaths()) return reply
        if (reply.digest == null) set("wire_capable", null)
        else wire.add(path to reply.digest)
        if (wire.size >= 32) flushWire()
        return reply
    }
    private fun flushWire() {
        if (wire.isEmpty()) return
        check(dataRoom(wire.sumOf { it.first.length * 2L + it.second.size + 128 } + 4096)) { "storage limit" }
        store.transaction {
            for ((path, digest) in wire) db.exec("INSERT OR REPLACE INTO bulk_wire VALUES (?,?,?)", generation, CacheStore.u(path), digest)
        }
        wire.clear()
    }
    /** Compare every transport page of the last complete generation. No server
     * version is treated as a metadata token. Changed pages take the normal path;
     * failure/reading/stop never promotes an unverified generation. */
    private fun verifyWire(): Boolean {
        val prior = old ?: return false
        if (!freshStage || prefetch == null || plan.op == "full" ||
            store.meta("bulk_complete")?.toLongOrNull() != prior ||
            store.meta("bulk_wire_complete")?.toLongOrNull() != prior) return false
        fun reservation(width: Int) = CacheWorker.MAX_BULK_BODY * (2L * width + 10)
        // Size every window to the heap that is free now. A width chosen once
        // at the start can stop fitting after the first window and must narrow
        // the next window instead of pausing the whole refresh.
        fun admit(): Int {
            var width = parallelism.coerceIn(1,16)
            while (width > 1 && !memoryRoom(reservation(width))) width--
            requireMemory(reservation(width))
            return width
        }
        var pool: java.util.concurrent.ExecutorService? = null
        var poolWidth = 0
        var cursor = ""
        var checked = 0
        try {
            while (true) {
                boundary()
                val rows = db.query("SELECT path,digest FROM bulk_wire WHERE g=? AND path>? ORDER BY path LIMIT ?", prior, cursor, verifyWindow) { it.text(0)!! to it.bytes(1)!! }
                if (rows.isEmpty()) break
                // Verification tasks return only the fingerprint. Their transport
                // buffers are released immediately, never decoded or queued.
                // Queue only bounded path/fingerprint metadata. Keep the worker
                // pool fed instead of waiting for the slowest of every 16 replies.
                for (window in rows.chunked(verifyWindow)) {
                    val width = admit()
                    if (width != poolWidth) {
                        pool?.let { it.shutdownNow(); check(it.awaitTermination(90, java.util.concurrent.TimeUnit.SECONDS)) { "catalog transport did not stop" } }
                        pool = java.util.concurrent.Executors.newFixedThreadPool(width) { task -> threadFactory(task) }
                        poolWidth = width
                    }
                    val transport = pool!!
                    val futures = ArrayList<java.util.concurrent.Future<Pair<Long, ByteArray?>>>(window.size)
                    fun submit(path: String) {
                        requests++
                        futures.add(transport.submit<Pair<Long, ByteArray?>> {
                            try { prefetch.invoke(LuaValue.str(path)).let { it.bytes to it.digest } }
                            catch (e: FetchFailure) {
                                // A removed scope or invalidated cursor is changed
                                // input. Re-enumerate; do not pause on a stale URL.
                                if (e.status in 400..499) e.receivedBytes to null else throw e
                            }
                        })
                    }
                    var matches = true
                    for (index in window.indices) {
                        val ahead = if (readerBusy()) 1 else width
                        while (futures.size < window.size && futures.size - index < ahead) submit(window[futures.size].first)
                        val future = futures[index]
                        if (index % 4 == 0) boundary(storage=false)
                        val (bytes, digest) = try {
                            while (!future.isDone) {
                                try { future.get(100, java.util.concurrent.TimeUnit.MILLISECONDS) }
                                catch (_: java.util.concurrent.TimeoutException) { boundary(storage=false) }
                            }
                            future.get()
                        } catch (e: java.util.concurrent.ExecutionException) {
                            failures++; val cause=e.cause
                            if (cause is FetchFailure) received += cause.receivedBytes
                            throw (cause as? Exception ?: e)
                        }
                        received += bytes
                        matches = matches && digest != null && digest.contentEquals(window[index].second)
                    }
                    if (!matches) return false
                    checked += window.size
                    work(checked, null)
                }
                cursor = rows.last().first
            }
            if (checked == 0) return false
            generation = prior
            set("reuse_derived", true)
            log("bulk: unchanged verified; retaining published catalog after $checked response fingerprints")
            return true
        } finally {
            pool?.let {
                it.shutdownNow()
                check(it.awaitTermination(90, java.util.concurrent.TimeUnit.SECONDS)) { "catalog transport did not stop" }
            }
        }
    }
    class MemoryPressure : RuntimeException("memory pressure")
    class FetchFailure(val receivedBytes: Long = 0L, val status: Int = 0) : RuntimeException("catalog unavailable")
    private var received = 0L
    private var failures = 0L
    private var percent = 0
    private var phaseName = "Preparing catalog"
    private var phaseStart = 0L
    private var phasePaused = 0L
    private var completedUnits = 0
    private var phaseTotal: Int? = null
    private val measuredPhases=listOf("Local indexing/publication","Secondary series","Finishing")
    private var futureMs:Long?=null
    private val completedPhaseMs=linkedMapOf<String,Long>()
    private fun work(done: Int = completedUnits, total: Int? = phaseTotal) {
        completedUnits = done; phaseTotal = total
        if (total != null && total > 0) {
            val p = when (phaseName) {
                "Local indexing/publication" -> 85 + done * 4 / total
                "Secondary series" -> 90 + done * 8 / total
                else -> percent
            }
            if (p > percent) tick(p)
        }
        val elapsed = (clock() - phaseStart - phasePaused).coerceAtLeast(0)
        val rate = if (done >= 3 && elapsed >= 1000) done * 1000.0 / elapsed else null
        onWork(mapOf("phase" to phaseName, "phase_done" to done, "phase_total" to total,
            "eta_s" to if(rate!=null && total!=null && futureMs!=null) kotlin.math.ceil((total-done)/rate+futureMs!!/1000.0).toLong() else null,
            "phase_eta_s" to if (rate != null && total != null && total > done)
                kotlin.math.ceil((total - done) / rate).toLong() else null))
    }
    private val old get() = store.meta("bulk_active")?.toLongOrNull()
    private fun key(s: String) = "bulk_stage_$s"
    private fun meta(s: String) = store.meta(key(s))
    private fun set(s: String, v: Any?) = store.setMeta(key(s), v)
    private fun tick(p: Int) {
        percent = maxOf(percent, p.coerceAtMost(99))
        set("pct", percent)
        progress(percent)
    }
    private fun requireMemory(growth: Long) {
        if (memoryRoom(growth)) return
        // Completed page models may be unreachable before the VM chooses to
        // collect them. Reclaim once before declaring actual pressure; the same
        // admission limit still has to pass, and no request/write is retried.
        val start = clock()
        System.gc()
        log("bulk: memory reclamation elapsedMs=${clock()-start}")
        if (!memoryRoom(growth)) throw MemoryPressure()
    }
    private fun boundary(storage: Boolean = true) {
        check(!stopped()) { "stopped" }
        val pausedAt = clock()
        idle()
        phasePaused += (clock() - pausedAt).coerceAtLeast(0)
        work()
        check(!stopped()) { "stopped" }
        requireMemory(2L * 1024 * 1024)
        if (storage) check(dataRoom(1)) { "storage limit" }
    }
    private fun ask(path: String): Map<*, *> {
        boundary()
        requireMemory(CacheWorker.MAX_BULK_BODY * 8)
        requests++
        val body = try {
            prefetch?.invoke(path)?.let { reply -> recordWire(path, reply); boundary(storage=false); reply.decode() } ?: fetch(path)
        } catch(e:Exception) {
            failures++
            if(e is FetchFailure) received += e.receivedBytes
            throw e
        }
        // Model bytes are the actual UTF-8 reply bytes supplied by the transport callback below.
        received += (body["_bulkBytes"] as? Number)?.toLong() ?: 0
        check(dataRoom(((body["_bulkBytes"] as? Number)?.toLong() ?: LuaValue.encode(body).size.toLong()) * 4L + 4096)) { "storage limit" }
        return body
    }
    private fun <T> phase(name: String, job: () -> T): T {
        val start = clock(); val before = requests; val bytes = received; val failed = failures
        phaseName = name.replaceFirstChar { it.uppercase() }
        val later=measuredPhases.dropWhile { it!=phaseName }.drop(1)
        val times=later.map { store.meta("bulk_timing_$it")?.toLongOrNull() }
        val sameSize=if(phaseName in measuredPhases) store.meta("bulk_timing_books")?.toLongOrNull()==db.query("SELECT count(*) FROM bulk_books WHERE g=?",generation) {it.long(0)}.first() else false
        futureMs=if(sameSize && times.all { it!=null }) times.filterNotNull().sum() else null
        phaseStart = start; phasePaused = 0L; work(0, null)
        try {
            val result=job()
            completedPhaseMs[phaseName]=(clock()-start-phasePaused).coerceAtLeast(0)
            return result
        } finally {
            log("bulk: $name requests=${requests-before} bytes=${received-bytes} failures=${failures-failed} elapsedMs=${clock()-start}")
        }
    }
    private fun items(body: Map<*, *>) = (body["items"] as? List<*>)?.map { it as? Map<*, *> ?: error("invalid item") } ?: error("items missing")
    private fun done(path: String, g: Long = generation) = db.query("SELECT 1 FROM bulk_pages WHERE g=? AND path=?", g, CacheStore.u(path)) { 1 }.isNotEmpty()
    private fun mark(path: String, g: Long = generation) = db.exec("INSERT OR IGNORE INTO bulk_pages VALUES (?,?)", g, CacheStore.u(path))
    private fun path(endpoint: String, q: Map<String, String>) = endpoint + "?" + MirrorLogic.encQuery(q)
    private fun insertRows(table: String, width: Int, rows: List<List<Any?>>) {
        // Android SQLite builds can retain the legacy 999-parameter limit.
        for (batch in rows.chunked(minOf(100, 900 / width))) {
            val tuple = "(" + List(width) { "?" }.joinToString(",") + ")"
            db.exec("INSERT OR REPLACE INTO $table VALUES " + List(batch.size) { tuple }.joinToString(","),
                *batch.flatten().toTypedArray())
        }
    }
    private fun member(kind: String, value: String, id: Long, context: Map<String, Any?>? = null, g: Long = generation) {
        if (g < 0 && db.query("SELECT 1 FROM bulk_books WHERE g=? AND id=?",generation,id) {1}.isEmpty()) {
            set("identity",null);error("catalog changed during enumeration")
        }
        val ix = BulkCatalog.indexParts(context?.get("seriesIndex"))
        db.exec("INSERT OR REPLACE INTO bulk_members VALUES (?,?,?,?,?,?,?,?)", g, kind, CacheStore.u(value), id,
            context?.let(LuaValue::encode), *ix.toTypedArray())
        IndexedLibrary.putMember(db,g,kind,value,id,context)
    }
    private fun rich(row: Map<*, *>, cached: Map<Long, Pair<ByteArray, Boolean>>? = null) {
        val id = (row["id"] as? Number)?.toLong() ?: error("book id missing")
        val manifest = (if (cached != null) cached[id] else db.query("SELECT item,status FROM bulk_books WHERE g=? AND id=?", generation, id) { it.bytes(0)!! to (it.text(1)!=null) }.firstOrNull()) ?: run {
            set("reconcile", true); return
        }
        val canonical = (LuaValue.parse(manifest.first) as Map<*, *>).entries.associate { it.key.toString() to it.value }.toMutableMap()
        var changed=false
        for (field in listOf("seriesId", "progressPercentage", "lastReadAt", "readStatus", "addedAt", "updatedAt", "hasCover", "thumbnailUrl", "detailUrl")) {
            if(canonical[field]!=row[field]){canonical[field]=row[field];changed=true}
        }
        for (field in listOf("rating", "pageCount", "tags")) if (row.containsKey(field) && canonical[field] != row[field]) {
            canonical[field] = row[field]; changed = true
        }
        if(manifest.second&&!changed)return
        db.exec("UPDATE bulk_books SET item=?,status=?,added=?,updated=? WHERE g=? AND id=?", LuaValue.encode(canonical),
            BulkCatalog.status(row["readStatus"]), row["addedAt"], row["updatedAt"], generation, id)
    }
    private fun context(row: Map<*, *>) = listOf("seriesId", "seriesName", "seriesIndex").associateWith { row[it] }
    // Keyset windows bound decoded memory and the number of writer commits, even on 10k+ libraries.
    private fun bookCount() = db.query("SELECT count(*) FROM bulk_books WHERE g=?", generation) { it.long(0)!!.toInt() }.single()
    private fun bookBatches(after: Long = 0, consume: (List<Map<*, *>>, Long) -> Unit) {
        var cursor = after
        while (true) {
            boundary()
            val bytes = db.query("SELECT coalesce(sum(n),0) FROM (SELECT length(item)+256 AS n FROM bulk_books WHERE g=? AND id>? ORDER BY id LIMIT 100)", generation, cursor) { it.long(0)!! }.single()
            requireMemory(bytes * 8)
            val batch = db.query("SELECT item FROM bulk_books WHERE g=? AND id>? ORDER BY id LIMIT 100", generation, cursor) {
                LuaValue.parse(it.bytes(0)!!) as Map<*, *>
            }
            if (batch.isEmpty()) return
            cursor = (batch.last()["id"] as Number).toLong()
            consume(batch, cursor)
        }
    }

    fun run(): String {
        log("bulk: start op=${plan.op}")
        BulkCatalog.initialize(db)
        val identity = plan.owner + "|" + plan.detailTemplate.orEmpty() + "|" + plan.strings("seed_lists").joinToString("|")
        if (plan.op == "full" || meta("identity") != identity || meta("g") == null) {
            // Clean only unpublished generations. The previous published cache stays intact.
            val keep = old ?: 0L
            val complete = store.meta("bulk_complete")?.toLongOrNull() ?: keep
            store.transaction {
                for (table in BulkCatalog.tables) db.exec("DELETE FROM $table WHERE g<>? AND g<>?", keep, complete)
                db.exec("DELETE FROM meta WHERE k LIKE 'bulk_stage_%'")
                generation = keep + 1
                freshStage = true
                set("g", generation); set("identity", identity); set("pct", 0); set("wire_capable", if (prefetch != null) "yes" else null)
            }
        } else generation = meta("g")!!.toLong()
        percent = meta("pct")?.toIntOrNull() ?: 0
        val start = clock()
        var outcome = "incomplete coverage"
        try {
            val verified = phase("response verification") { verifyWire() }
            if (verified) {
                phase("dynamic replies") { replies(force=true) }; tick(99)
            } else {
                phase("manifest") { manifest() }; tick(15)
                phase("section metadata") { sections() }; tick(20)
                phase("memberships") { scopes() }; tick(35)
                phase("dynamic selections") { dynamic() }; tick(50)
                phase("missing-row batches") { hydrate() }; tick(60)
                phase("ordering sequences") { ordering() }; tick(85)
                // Membership/order pages can reveal an insertion absent from the
                // earlier manifest. Verify in SQLite rather than re-reading every
                // canonical JSON record on every ordering pass.
                if (db.query("SELECT 1 FROM bulk_ranks r WHERE r.g=? AND NOT EXISTS (SELECT 1 FROM bulk_books b WHERE b.g=r.g AND b.id=r.id) UNION ALL SELECT 1 FROM bulk_members m WHERE m.g=? AND NOT EXISTS (SELECT 1 FROM bulk_books b WHERE b.g=m.g AND b.id=m.id) LIMIT 1", generation, generation) { 1 }.isNotEmpty()) set("reconcile", true)
                if (meta("reconcile") != null) { set("identity", null); error("catalog changed during enumeration") }
                phase("local indexing/publication") { reuseDerived(); derive(); publishBase() }; tick(90)
                phase("secondary series") { secondary() }; tick(99)
            }
            flushWire()
            phase("finishing") {
            boundary()
            work(0, 2)
            store.transaction {
                if (store.meta("run_op") == "full" || store.meta("full_at") == null) store.setMeta("full_at", stamp())
                plan.m["lib_version"]?.let { store.setMeta("lib_version", LuaValue.text(it)) }
                // A normal rebuild may inherit secondary contexts without
                // fetching them. Only a Full run can seal complete provenance.
                val wasFull = plan.op == "full" || (plan.op == "resume" && store.meta("run_op") == "full")
                if ((wasFull && meta("wire_capable") == "yes") || verified) store.setMeta("bulk_wire_complete", generation)
                else store.setMeta("bulk_wire_complete", null)
                store.setMeta("bulk_complete", generation)
                db.exec("DELETE FROM meta WHERE k LIKE 'bulk_stage_%'")
                // Release old generations only after a complete successful run.
                for (table in BulkCatalog.tables) db.exec("DELETE FROM $table WHERE g<>?", generation)
            }
            work(1, 2)
            store.retireLegacyCatalog()
            work(2, 2)
            }
            // Resume/incremental work may skip completed stages; it cannot train a full-run ETA.
            if(plan.op=="full") store.transaction {
                for((name,ms) in completedPhaseMs) store.setMeta("bulk_timing_$name",ms)
                store.setMeta("bulk_timing_books",db.query("SELECT count(*) FROM bulk_books WHERE g=?",generation) {it.long(0)}.first())
            }
            progress(100)
            outcome = "finished"
            return outcome
        } catch (e: Exception) {
            set("pct", percent)
            log("bulk: paused (${e.message?.takeIf { it in setOf("stopped", "storage limit", "memory pressure") } ?: "incomplete coverage"}); published generation retained")
            outcome = if (stopped()) "stopped" else if (e.message == "storage limit") "storage limit" else if(e is MemoryPressure) "memory pressure" else if(e is FetchFailure) "unreachable" else "incomplete coverage"
            return outcome
        } finally {
            log("bulk: finish result=$outcome requests=$requests bytes=$received failures=$failures elapsedMs=${clock()-start} databaseBytes=${store.fileBytes()}")
        }
    }
    private fun manifest() {
        if (meta("manifest_done") != null) return
        var cursor = meta("cursor")
        var restarted = false
        var saved = bookCount()
        while (true) {
            val query = linkedMapOf("size" to "200")
            val detailQuery = plan.detailTemplate?.let { MirrorLogic.parseQuery(MirrorLogic.splitPath(it).second) }.orEmpty()
            for (field in listOf("deviceId", "variant")) detailQuery[field]?.let { query[field] = it }
            cursor?.let { query["cursor"] = it }
            val request = path("$base/manifest", query)
            val body = ask(request)
            if (body["restartRequired"] == true) {
                check(!restarted) { "manifest repeatedly restarted" }; restarted = true
                wire.clear()
                store.transaction {
                    for (table in BulkCatalog.tables) db.exec("DELETE FROM $table WHERE g=?", generation)
                    set("cursor", null)
                }
                cursor = null; saved = 0; continue
            }
            val next = body["nextCursor"] as? String
            val more = body["hasNext"] == true
            check(!more || (!next.isNullOrEmpty() && next != cursor && !done("cursor:$next"))) { "manifest cursor did not advance" }
            store.transaction {
                val records = ArrayList<List<Any?>>()
                val members = ArrayList<List<Any?>>()
                val digest = java.security.MessageDigest.getInstance("SHA-256")
                for (book in items(body)) {
                    val id = (book["id"] as? Number)?.toLong() ?: error("manifest id missing")
                    check(id > 0)
                    val encoded = LuaValue.encode(book)
                    records.add(listOf(generation, id, encoded, digest.digest(encoded),
                        book["title"]?.let { CacheStore.u(it.toString()) }, book["seriesName"]?.let { CacheStore.u(it.toString()) }) +
                        BulkCatalog.indexParts(book["seriesIndex"]) + listOf(null, null, null))
                    for (author in (book["authors"] as? List<*>).orEmpty())
                        members.add(listOf(generation, "author", CacheStore.u(author.toString()), id, null, null, null, null))
                    for (format in (book["formats"] as? List<*>).orEmpty())
                        members.add(listOf(generation, "format", CacheStore.u(format.toString().lowercase()), id, null, null, null, null))
                }
                insertRows("bulk_books", 12, records)
                insertRows("bulk_members", 8, members)
                cursor?.let { mark("cursor:$it") }
                set("cursor", next)
                if (!more) set("manifest_done", true)
            }
            saved += items(body).size
            work(saved, if (more) null else saved)
            if (!more) return
            cursor = next
        }
    }
    /** Only transport/parse runs concurrently. The owning worker commits each response
     * and its cursor together, and checks the reading/stop gate before every window.
     * At most sixteen bounded raw replies and one decoded page are retained, with
     * a smaller window under pressure. */
    private class PageSource(
        val endpoint: String, val query: Map<String, String>, val tag: String, val g: Long,
        val onPage: (Map<*, *>) -> Unit = {}, val consume: (Map<*, *>, Int) -> Unit,
    ) {
        var page = 1; var total = 0; var known = false; var bucketsRequested = false
        var writeBatch: ((List<Map<*, *>>, Int) -> Unit)? = null
        var prepareBatch: ((List<Map<*, *>>, Int) -> (() -> Unit))? = null
        var replayWholeSection = false
        var cachedBody: Map<*, *>? = null
        var cachedStorageBytes = 0L
    }

    private fun pageSources(sources: List<PageSource>) {
        if (sources.isEmpty()) return
        val queue = java.util.ArrayDeque<PageSource>()
        for (source in sources.distinctBy { path(it.endpoint, it.query) to it.g }) {
            val savedTotal = if (freshStage && source.g == generation) null else meta("total:${source.tag}")
            source.total = savedTotal?.toIntOrNull() ?: 0
            source.known = savedTotal != null
            queue.add(source)
        }
        val width = parallelism.coerceIn(1, 16)
        val pool = java.util.concurrent.Executors.newFixedThreadPool(width) { task -> threadFactory(task) }
        data class Page(val source: PageSource, val request: String, val number: Int,
            val discovery: Boolean, val wireRequest: String, val answer: java.util.concurrent.Future<PageReply>)
        val pending = java.util.ArrayDeque<Page>()
        data class Prepared(val write: () -> Unit, val source: PageSource, val request: String,
            val total: Int, val units: Int)
        val prepared = ArrayList<Prepared>()
        var reservedGrowth = 0L
        fun flush() {
            if (prepared.isEmpty()) return
            boundary(storage=false)
            check(dataRoom(reservedGrowth)) { "storage limit" }
            store.transaction {
                for (page in prepared) {
                    page.write(); mark(page.request, page.source.g); set("total:${page.source.tag}", page.total)
                }
            }
            val units = prepared.sumOf { it.units }
            prepared.clear(); reservedGrowth = 0
            work(completedUnits + units, null)
        }
        fun reservation(n: Int) = CacheWorker.MAX_BULK_BODY *
            if (prefetch == null) 8L * n else 2L * n + 10L
        fun await(page: Page): PageReply = try {
            while (!page.answer.isDone) {
                try { page.answer.get(100, java.util.concurrent.TimeUnit.MILLISECONDS) }
                catch (_: java.util.concurrent.TimeoutException) { boundary(storage=false) }
            }
            page.answer.get()
        } catch (e: java.util.concurrent.ExecutionException) {
            failures++
            val cause = e.cause
            if (cause is FetchFailure) received += cause.receivedBytes
            throw (cause as? Exception ?: e)
        }
        try {
            boundary()
            while (queue.isNotEmpty() || pending.isNotEmpty()) {
                // While the reader is in use, one request at a time: on a shared
                // or small host the server's work for sixteen replies takes the
                // CPU the reader needs to draw.
                var slots = if (readerBusy()) 1 else width
                // Raw transport may briefly own both its output buffer and a
                // copied body; only one model is decoded on the owner thread.
                while (slots > 1 && !memoryRoom(reservation(slots))) slots--
                requireMemory(reservation(slots))
                while (queue.isNotEmpty() && pending.size < slots) {
                    val source = queue.removeFirst()
                    var request: String
                    var completed: Boolean
                    while (true) {
                        request = path(source.endpoint, source.query + mapOf("page" to source.page.toString(), "size" to "100"))
                        completed = !(freshStage && source.g == generation) && done(request, source.g)
                        if (!completed) break
                        source.page++
                        if ((source.page - 1) * 100 >= source.total) break
                    }
                    if (completed) continue
                    val at = source.page
                    val discovery = !source.known
                    // The bucket index describes the entire ordered source,
                    // not this page. Keep canonical checkpoint paths compatible
                    // with interrupted older runs, but fetch that index once.
                    val wireQuery = if (source.query["buckets"] == "1" && source.bucketsRequested)
                        source.query - "buckets" else source.query
                    val wireRequest = path(source.endpoint, wireQuery + mapOf("page" to at.toString(), "size" to "100"))
                    source.bucketsRequested = true
                    val cachedBody = source.cachedBody
                    val answer: java.util.concurrent.Future<PageReply> = if (cachedBody != null) {
                        java.util.concurrent.CompletableFuture.completedFuture(PageReply(0, source.cachedStorageBytes) { cachedBody })
                    } else {
                        requests++
                        pool.submit<PageReply> {
                            prefetch?.invoke(wireRequest) ?: fetch(wireRequest).let { body ->
                                PageReply((body["_bulkBytes"] as? Number)?.toLong() ?: 0L) { body }
                            }
                        }
                    }
                    pending.add(Page(source, request, at, discovery, wireRequest, answer))
                    source.page++
                    if (source.known && (source.page - 1) * 100 < source.total) queue.add(source)
                }
                if (pending.isEmpty()) continue
                val page = pending.removeFirst()
                val reply = await(page)
                if (reply.bytes > 0) recordWire(page.wireRequest, reply)
                received += reply.bytes
                boundary(storage=false)
                val body = try { reply.decode() } catch (e: Exception) { failures++; throw e }
                val growth = (if (prefetch == null) (body["_bulkBytes"] as? Number)?.toLong()
                    ?: LuaValue.encode(body).size.toLong() else reply.storageBytes) * 4L + 4096
                val source = page.source
                if (source.replayWholeSection && source.cachedBody == null) {
                    source.cachedBody = body; source.cachedStorageBytes = reply.storageBytes
                }
                val rows = items(body)
                if (source.endpoint == "$base/books") check(rows.size <= 100) { "oversized book page" }
                source.total = (body["total"] as? Number)?.toInt() ?: rows.size
                check(source.total >= 0 && (rows.isNotEmpty() || (page.number - 1) * 100 >= source.total)) { "incomplete page" }
                val start = (page.number - 1) * 100
                val prepare = source.prepareBatch
                if (prepare != null) {
                    // Only fixed-column membership/rank records are retained,
                    // never decoded reply trees. Eight cursors commit together.
                    source.onPage(body)
                    prepared.add(Prepared(prepare(rows, start), source, page.request, source.total, rows.size))
                    reservedGrowth += growth
                    if (prepared.size == 8) flush()
                } else {
                    flush()
                    check(dataRoom(growth)) { "storage limit" }
                    store.transaction {
                        source.onPage(body)
                        source.writeBatch?.invoke(rows, start)
                            ?: rows.forEachIndexed { n, row -> source.consume(row, start + n) }
                        mark(page.request, source.g); set("total:${source.tag}", source.total)
                    }
                    work(completedUnits + rows.size, null)
                }
                source.known = true
                if (page.discovery && (source.page - 1) * 100 < source.total) queue.add(source)
            }
            flush()
        } finally {
            pool.shutdownNow()
            // A transport that ignores interruption must finish before the worker
            // releases its account lifetime. No task can write SQLite or publish.
            check(pool.awaitTermination(90, java.util.concurrent.TimeUnit.SECONDS)) { "catalog transport did not stop" }
        }
    }
    private fun pages(endpoint: String, query: Map<String, String>, tag: String, g: Long = generation, onPage: (Map<*, *>) -> Unit = {}, consume: (Map<*, *>, Int) -> Unit) =
        pageSources(listOf(PageSource(endpoint, query, tag, g, onPage, consume)))
    private fun sections() {
        val sources = ArrayList<PageSource>()
        for (section in listOf("libraries", "collections", "smart-scopes", "authors", "series")) {
            val source = PageSource("$base/sections/$section", emptyMap(), "section:$section", generation, consume={ _, _ -> })
            source.replayWholeSection = section in setOf("libraries", "collections", "smart-scopes")
            var cachedRows: List<List<Any?>>? = null
            source.writeBatch = { rows, start ->
                // These three endpoints return the whole section, ignoring page.
                // Reuse their one reply/encoding while preserving the established
                // persisted projection and compatible logical checkpoints.
                val encoded = cachedRows ?: rows.mapIndexed { index, row ->
                    listOf(generation, section, index, LuaValue.encode(row),
                        row["title"]?.let { CacheStore.u(it.toString()) }, row["count"] ?: 0L,
                        row["readingCount"] ?: 0L, row["finishedCount"] ?: 0L,
                        row["id"]?.let { CacheStore.u(it.toString()) }, row["letter"] ?: BulkCatalog.letter(row["title"]?.toString()?.let(LuaValue::utf8)))
                }
                if (source.replayWholeSection) cachedRows = encoded
                insertRows("bulk_sections", 10, encoded.mapIndexed { index, values -> values.toMutableList().apply { set(2, start + index) } })
            }
            sources.add(source)
        }
        for (section in listOf("authors", "series")) sources.add(PageSource("$base/sections/$section", mapOf("sort" to "name_desc"), "section:$section:name_desc", generation) { row, pos ->
            db.exec("INSERT OR REPLACE INTO bulk_section_ranks VALUES (?,?,?,?,?)", generation, section, "name_desc", row["id"]?.let { CacheStore.u(it.toString()) }, pos)
        })
        pageSources(sources)
        replies()
    }
    private fun replyPaths() = (plan.strings("entries") + listOf("$base/root", "$base/dashboard", "$base/dashboard/discover",
            "$base/dashboard/sections/want-to-read", "$base/dashboard/sections/up-next-in-series")).distinct()
    private fun replies(force: Boolean = false) {
        val entries = replyPaths()
        for (request in entries) {
            if (!force && done(request)) continue
            val fresh = ask(request).filterKeys { it != "_bulkBytes" }
            val saved = old?.let { prior -> db.query("SELECT body FROM bulk_replies WHERE g=? AND path=?",prior,CacheStore.u(request)) {LuaValue.parse(it.bytes(0)!!)}.firstOrNull() }
            val full = if(plan.op=="resume") (store.meta("run_op") ?: "full")=="full" else plan.op=="full"
            val body = CacheRules.settle(saved,fresh,if(full) "full" else "refresh")
            store.transaction { db.exec("INSERT OR REPLACE INTO bulk_replies VALUES (?,?,?)", generation, CacheStore.u(request), LuaValue.encode(body)); mark(request) }
        }
    }
    private fun entries(section: String, g: Long = generation): List<Map<*, *>> {
        val bytes = db.query("SELECT coalesce(sum(length(item)+256),0) FROM bulk_sections WHERE g=? AND section=?", g, section) { it.long(0)!! }.single()
        requireMemory(bytes * 8)
        return db.query("SELECT item FROM bulk_sections WHERE g=? AND section=? ORDER BY pos", g, section) { LuaValue.parse(it.bytes(0)!!) as Map<*, *> }
    }
    private fun scopes() {
        val sources = ArrayList<PageSource>()
        for ((section, selector) in listOf("libraries" to "libraryId", "collections" to "collectionId", "smart-scopes" to "smartScopeId"))
            for (entry in entries(section)) {
                val value = entry["id"].toString()
                val source = PageSource("$base/books", mapOf(selector to value), "$selector:$value", generation, consume={ _, _ -> })
                source.prepareBatch = { rows, start ->
                    val records = rows.mapIndexed { index, row ->
                        listOf(generation, selector, CacheStore.u(value), (row["id"] as Number).toLong(),
                            LuaValue.encode(mapOf("_booksyncRank" to start + index)), null, null, null)
                    }
                    val write: () -> Unit = { insertRows("bulk_members", 8, records) }
                    write
                }
                sources.add(source)
            }
        pageSources(sources)
    }
    private fun source(sort: String, direction: String, enrich: Boolean = false): PageSource {
        val q = linkedMapOf("sort" to sort, "order" to direction)
        if (sort == "author" || sort == "title") q["buckets"] = "1"
        var buckets = emptyList<Map<*, *>>()
        return PageSource("$base/books", q, MirrorLogic.encQuery(q), generation, onPage = { body ->
            if (body.containsKey("buckets")) buckets = (body["buckets"] as? List<*>)?.mapNotNull { it as? Map<*, *> }.orEmpty()
        }, consume = { _, _ -> }).also { source ->
            fun records(rows: List<Map<*, *>>, start: Int, cached: Map<Long, Pair<ByteArray, Boolean>>? = null) = rows.mapIndexed { index, row ->
                // Recently added covers every accessible book and read state.
                if (enrich) rich(row, cached)
                val pos = start + index
                val letter = buckets.lastOrNull { ((it["index"] as? Number)?.toInt() ?: Int.MAX_VALUE) <= pos }?.get("key")?.toString()
                    ?: BulkCatalog.letter((if (sort == "title") row["title"] else (row["authors"] as? List<*>)?.firstOrNull())?.toString()?.let(LuaValue::utf8))
                listOf(generation, sort, direction, (row["id"] as Number).toLong(), pos, letter)
            }
            if (enrich) source.writeBatch = { rows, start ->
                val ids = rows.map { (it["id"] as Number).toLong() }
                check(ids.distinct().size == ids.size) { "duplicate book page" }
                val placeholders = ids.joinToString(",") { "?" }
                val bytes = db.query("SELECT coalesce(sum(length(item)+256),0) FROM bulk_books WHERE g=? AND id IN ($placeholders)", generation, *ids.toTypedArray()) { it.long(0)!! }.single()
                requireMemory(bytes * 8)
                val cached = db.query("SELECT id,item,status FROM bulk_books WHERE g=? AND id IN ($placeholders)", generation, *ids.toTypedArray()) {
                    it.long(0)!! to (it.bytes(1)!! to (it.text(2) != null))
                }.toMap()
                insertRows("bulk_ranks", 6, records(rows, start, cached))
            }
            else source.prepareBatch = { rows, start ->
                val values = records(rows, start)
                val write: () -> Unit = { insertRows("bulk_ranks", 6, values) }
                write
            }
        }
    }

    private fun dynamic() = pageSources(listOf(source("recently_added", "desc", enrich = true)))
    private fun hydrate() {
        while (true) {
            boundary()
            val ids = db.query("SELECT id FROM bulk_books WHERE g=? AND status IS NULL ORDER BY id LIMIT 100", generation) { it.long(0)!! }
            if (ids.isEmpty()) return
            val request = path("$base/books", mapOf("ids" to ids.joinToString(","), "size" to "100"))
            val body = ask(request)
            store.transaction {
                for (row in items(body)) rich(row)
                // Missing IDs are explicitly inaccessible/deleted, never endlessly retried.
                for (id in ids) db.exec("DELETE FROM bulk_books WHERE g=? AND id=? AND status IS NULL", generation, id)
            }
            work(completedUnits + ids.size, null)
        }
    }
    private fun ordering() {
        // These sort keys are not projected by manifest/list rows (author sortName,
        // publication date, status-updated tie breaker). Retain both directions: ties
        // and NULLS LAST mean descending is not reverse(ascending).
        pageSources(listOf("title", "author", "published", "recently_read", "series").flatMap { sort ->
            listOf("asc", "desc").map { direction -> source(sort, direction) }
        })
    }
    /** The API has no complete delta token. Reuse derived data only after the
     * complete current inputs (including hidden server ranks and scope memberships)
     * have been verified. Same counts or a matching manifest version are insufficient. */
    private fun reuseDerived() {
        if (meta("reuse_derived") != null || meta("base_published") != null) return
        if (plan.op == "full" || (plan.op == "resume" && (store.meta("run_op") ?: "full") == "full")) return
        val prior = old ?: return
        if (prior == generation || store.meta("bulk_complete")?.toLongOrNull() != prior) return
        fun same(table: String, columns: String, filter: String = "1"): Boolean {
            for ((a, b) in listOf(generation to prior, prior to generation)) {
                boundary()
                if (db.query("SELECT $columns FROM $table WHERE g=? AND $filter EXCEPT SELECT $columns FROM $table WHERE g=? AND $filter LIMIT 1", a, b) { 1 }.isNotEmpty()) return false
            }
            return true
        }
        if (!same("bulk_books", "id,item,manifest,title,series,ix1,ix2,ix,status,added,updated") ||
            !same("bulk_sections", "section,pos,item,name,n,reading,finished,id,letter") ||
            !same("bulk_section_ranks", "section,direction,id,pos") ||
            !same("bulk_ranks", "kind,direction,id,pos,letter") ||
            !same("bulk_members", "kind,value,id,context,ix1,ix2,ix",
                "kind IN ('author','format','libraryId','collectionId','smartScopeId')")) return
        boundary()
        store.transaction {
            db.exec("INSERT OR REPLACE INTO bulk_members SELECT ?,kind,value,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind IN ('series','seriesId','primarySeriesId')", generation, prior)
            db.exec("INSERT OR REPLACE INTO bulk_heads SELECT ?,identity,head FROM bulk_heads WHERE g=?", generation, prior)
            set("derived", true); set("reuse_derived", true)
        }
        log("bulk: unchanged verified; retaining derived indexes and secondary memberships")
    }
    private fun derive() {
        if (meta("derived") != null) return
        val series = entries("series")
        val byId = series.groupBy { it["seriesId"].toString() }
        val byName = series.groupBy { it["title"] }
        val total = bookCount()
        val cursor = meta("derive_cursor")?.toLongOrNull() ?: 0L
        var count = db.query("SELECT count(*) FROM bulk_books WHERE g=? AND id<=?", generation, cursor) { it.long(0)!!.toInt() }.single()
        work(count, total * 2)
        bookBatches(cursor) { batch, last ->
            check(dataRoom(batch.sumOf { LuaValue.encode(context(it)).size.toLong() } * 4 + 16384)) { "storage limit" }
            store.transaction {
                for (book in batch) {
                    val id = (book["id"] as Number).toLong()
                    val name = book["seriesName"] as? String ?: continue
                    val sid = book["seriesId"]?.toString()
                    val matching = if (sid != null) byId[sid].orEmpty() else byName[name].orEmpty()
                    val c = context(book)
                    member("series", name.trim().lowercase(), id, c)
                    if (matching.size == 1) {
                        val matched = matching.single()["seriesId"].toString()
                        member("seriesId", matched, id, c); member("primarySeriesId", matched, id, c)
                    }
                }
                set("derive_cursor", last)
            }
            count += batch.size
            work(count, total * 2)
        }
        work(total, total * 2)
        set("derived", true)
    }
    private fun publishBase() {
        if (meta("base_published") != null) return
        val total = bookCount()
        var count = 0
        // No whole-catalog map or search-text copy. Committed batches are idempotent on resume.
        if (meta("reuse_derived") == null) bookBatches { batch, _ ->
            val searches = batch.map { it["id"] to CacheStore.searchText(it) }
            check(dataRoom(searches.sumOf { it.second.toByteArray(Charsets.UTF_8).size.toLong() } * 2 + 16384)) { "storage limit" }
            store.transaction {
                for (book in batch) IndexedLibrary.put(db,generation,plan.owner,book)
                for ((id, text) in searches) {
                    db.exec("INSERT OR IGNORE INTO books(id) VALUES (?)", id)
                    db.exec("UPDATE books SET search=? WHERE id=?", text, id)
                }
            }
            count += batch.size
            work(total + count, total * 2)
        }
        boundary()
        store.transaction {
            // Previously fetched detail-only fields survive until observed metadata changes.
            if (meta("reuse_derived") == null) {
                db.exec("UPDATE books SET detail=NULL,detail_at=NULL WHERE id IN (SELECT n.id FROM bulk_books n JOIN bulk_books o ON o.id=n.id WHERE n.g=? AND o.g=? AND (n.manifest<>o.manifest OR n.updated<>o.updated))", generation, old ?: 0L)
                db.exec("UPDATE books SET item=NULL,item_at=? WHERE id IN (SELECT id FROM bulk_books WHERE g=?)", stamp(), generation)
                db.exec("DELETE FROM books WHERE id NOT IN (SELECT id FROM bulk_books WHERE g=?)", generation)
                // Copy old secondary contexts before the base becomes visible.
                old?.takeIf { it != generation }?.let { prior ->
                    set("previous", prior)
                    db.exec("INSERT OR IGNORE INTO bulk_heads SELECT ?,identity,head FROM bulk_heads WHERE g=?",generation,prior)
                    for (entry in entries("series")) {
                        val sid = entry["seriesId"]?.toString() ?: continue
                        val primary = db.query("SELECT count(*) FROM bulk_members WHERE g=? AND kind='primarySeriesId' AND value=?", generation, sid) { it.long(0)!! }.first()
                        if (primary == (entry["count"] as? Number)?.toLong()) continue
                        db.exec("INSERT OR IGNORE INTO bulk_members SELECT ?,kind,value,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='seriesId' AND value=? AND id IN (SELECT id FROM bulk_books WHERE g=?)", generation, prior, sid, generation)
                        entry["title"]?.toString()?.trim()?.lowercase()?.let { name ->
                            db.exec("INSERT OR IGNORE INTO bulk_members SELECT ?,kind,value,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='series' AND value=? AND id IN (SELECT id FROM bulk_books WHERE g=?)", generation, prior, CacheStore.u(name), generation)
                        }
                    }
                }
            }
            for ((request, bytes) in db.query("SELECT path,body FROM bulk_replies WHERE g=?", generation) { LuaValue.str(it.text(0)!!) to it.bytes(1)!! }) {
                val server = plan.server
                store.putEntry(MirrorLogic.key(plan.owner, server, request), request, LuaValue.parse(bytes), stamp())
            }
            store.setMeta("bulk_active", generation); store.setMeta("bulk_at", stamp()); set("base_published", true)
        }
    }
    private fun seriesNames(prior: Long?, previousSeries: List<Map<*, *>>) {
        val previousByName = previousSeries.groupBy { it["title"]?.toString()?.trim()?.lowercase() }
        val groups = entries("series").groupBy { it["title"]?.toString()?.trim()?.lowercase() }
        val writes = arrayListOf<() -> Unit>()
        fun flush() {
            if (writes.isNotEmpty()) {
                store.transaction { writes.forEach { it() } }
                writes.clear()
            }
        }
        fun enqueue(write: () -> Unit) { writes.add(write); if (writes.size == 100) flush() }
        val offset = completedUnits
        for ((index, group) in groups.entries.withIndex()) {
            if (index % 100 == 0) {
                flush(); boundary()
                work(offset + index, offset + groups.size)
            }
            val (name, rows) = group
            if (name == null) continue
            val series = rows.mapNotNull { it["seriesId"]?.toString() }.distinct()
            val ambiguous = series.size != 1
            val tag = "secondary-name:$name"
            val changed = prior == null || db.query("SELECT 1 FROM bulk_members m LEFT JOIN bulk_books o ON o.g=? AND o.id=m.id LEFT JOIN bulk_books n ON n.g=? AND n.id=m.id WHERE m.g IN (?,?) AND m.kind='series' AND m.value=? AND (o.id IS NULL OR n.id IS NULL OR n.manifest<>o.manifest OR coalesce(n.updated,'')<>coalesce(o.updated,'')) LIMIT 1", prior, generation, prior, generation, CacheStore.u(name)) { 1 }.isNotEmpty()
            val oldSeries = if(prior==null) null else previousByName[name].orEmpty().mapNotNull { it["seriesId"]?.toString() }.toSet()
            if (ambiguous && prior != null && !changed && oldSeries == series.toSet() && done(tag,prior)) {
                enqueue {
                    db.exec("DELETE FROM bulk_members WHERE g=? AND kind='series' AND value=?",generation,CacheStore.u(name))
                    db.exec("INSERT INTO bulk_members SELECT ?,'series',value,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='series' AND value=?",generation,prior,CacheStore.u(name))
                    mark(tag)
                }
            } else if (ambiguous) {
                flush()
                pages("$base/books",mapOf("series" to name,"sort" to "series","order" to "asc"),tag,-generation) {row,_->
                    member("series",name,(row["id"] as Number).toLong(),context(row),-generation)
                }
                boundary()
                store.transaction {
                    val expected = if(series.isEmpty()) meta("total:$tag")?.toLongOrNull() ?: -1L else db.query("SELECT count(DISTINCT id) FROM bulk_members WHERE g=? AND kind='seriesId' AND value IN (${series.joinToString(",") {"?"}})",generation,*series.toTypedArray()) {it.long(0)!!}.first()
                    val received = db.query("SELECT count(*) FROM bulk_members WHERE g=? AND kind='series' AND value=?",-generation,CacheStore.u(name)) {it.long(0)!!}.first()
                    check(expected==received) {"incomplete named series"}
                    db.exec("DELETE FROM bulk_members WHERE g=? AND kind='series' AND value=?",generation,CacheStore.u(name))
                    db.exec("INSERT INTO bulk_members SELECT ?,'series',value,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='series' AND value=?",generation,-generation,CacheStore.u(name))
                    mark(tag)
                }
            } else {
                // Rebuild even when the ID feed was reused: the copied contextual
                // membership must replace the primary row made by derive().
                enqueue {
                    db.exec("DELETE FROM bulk_members WHERE g=? AND kind='series' AND value=?",generation,CacheStore.u(name))
                    for (sid in series) db.exec("INSERT OR REPLACE INTO bulk_members SELECT ?,'series',?,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='seriesId' AND value=?",generation,CacheStore.u(name),generation,sid)
                }
            }
        }
        flush()
    }

    private fun secondary() {
        if (meta("reuse_derived") != null) return
        val prior = meta("previous")?.toLongOrNull()
        val series = entries("series")
        val previousSeries = prior?.let { entries("series", it) }.orEmpty()
        val previousById = previousSeries.associateBy { it["seriesId"].toString() }
        val currentByName = series.groupBy { it["title"]?.toString()?.trim()?.lowercase() }
        val total = series.size + series.map { it["title"]?.toString()?.trim()?.lowercase() }.distinct().size
        for ((index, entry) in series.withIndex()) {
            if (index % 100 == 0) { boundary(); work(index, total) }
            val sid = entry["seriesId"]?.toString() ?: continue
            val count = (entry["count"] as? Number)?.toLong() ?: 0L
            val primary = db.query("SELECT count(*) FROM bulk_members WHERE g=? AND kind='primarySeriesId' AND value=?", generation, sid) { it.long(0)!! }.first()
            if (primary == count) continue
            val known = db.query("SELECT count(*) FROM bulk_books b WHERE g=? AND id IN (SELECT id FROM bulk_members WHERE g=? AND kind='seriesId' AND value=?)", generation, generation, sid) { it.long(0)!! }.first()
            val previous = previousById[sid]
            val changed = prior == null || db.query("SELECT 1 FROM bulk_members m LEFT JOIN bulk_books o ON o.g=? AND o.id=m.id LEFT JOIN bulk_books n ON n.g=? AND n.id=m.id WHERE m.g IN (?,?) AND m.kind='seriesId' AND m.value=? AND (o.id IS NULL OR n.id IS NULL OR n.manifest<>o.manifest OR coalesce(n.updated,'')<>coalesce(o.updated,'')) LIMIT 1", prior, generation, prior, generation, sid) { 1 }.isNotEmpty()
            if (known == count && (previous == null || (!changed && previous["count"] == entry["count"]))) continue
            val tag = "secondary:$sid"
            pages("$base/books", mapOf("seriesId" to sid, "sort" to "series", "order" to "asc"), tag, -generation) { row, _ ->
                member("seriesId", sid, (row["id"] as Number).toLong(), context(row), -generation)
            }
            boundary()
            val receivedCount = db.query("SELECT count(*) FROM bulk_members WHERE g=? AND kind='seriesId' AND value=?", -generation, sid) { it.long(0)!! }.first()
            if (receivedCount != count) { set("identity", null); error("series membership changed during enumeration") }
            store.transaction {
                db.exec("DELETE FROM bulk_members WHERE g=? AND kind='seriesId' AND value=?", generation, sid)
                db.exec("INSERT INTO bulk_members SELECT ?,kind,value,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='seriesId' AND value=?", generation, -generation, sid)
                // A name route is the union of distinct IDs, never a merge of server series identities.
                val name = entry["title"]?.toString()?.trim()?.lowercase()
                if (name != null) {
                    val matching = currentByName[name].orEmpty().mapNotNull { it["seriesId"]?.toString() }
                    db.exec("DELETE FROM bulk_members WHERE g=? AND kind='series' AND value=?", generation, CacheStore.u(name))
                    for (id in matching.sorted()) db.exec("INSERT OR REPLACE INTO bulk_members SELECT ?,'series',?,id,context,ix1,ix2,ix FROM bulk_members WHERE g=? AND kind='seriesId' AND value=?", generation, CacheStore.u(name), generation, id)
                }
            }
        }
        work(series.size, total)
        seriesNames(prior, previousSeries)
        work(total, total)
    }
}

/**
 * The plugin touches [marker] (orbit-cache/reader-active, Library.userActive) as the
 * reader navigates. Busy while it was touched in the last [windowMs]; the file is
 * looked at no more often than every [recheckMs].
 */
class ReaderActivity(private val marker: java.io.File, private val now: () -> Long = System::currentTimeMillis,
                     private val windowMs: Long = 3000, private val recheckMs: Long = 250) {
    private var checkedAt = Long.MIN_VALUE
    private var busy = false
    @Synchronized fun busy(): Boolean {
        val t = now()
        if (checkedAt == Long.MIN_VALUE || t - checkedAt !in 0 until recheckMs) {
            checkedAt = t
            val touched = marker.lastModified()
            busy = touched > 0 && t - touched in 0 until windowMs
        }
        return busy
    }
}
