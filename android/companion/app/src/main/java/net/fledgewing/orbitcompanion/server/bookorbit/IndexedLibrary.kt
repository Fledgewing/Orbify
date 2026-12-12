// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import java.util.Locale

/** Exact neutral filter/sort keys, materialized by the catalog writer. Window reads
 * select in SQLite and decode only the requested display rows. Triggers invalidate
 * derived rows on every catalog mutation, including old cache write paths. */
internal object IndexedLibrary {
    val tables = listOf("library_index", "library_terms", "library_members", "library_overrides", "library_local", "library_local_state")
    fun initialize(db: Sql) {
        db.exec("CREATE TABLE IF NOT EXISTS library_index(g INTEGER,id INTEGER,body BLOB,title TEXT,author TEXT,series TEXT,search TEXT,status TEXT,wtr INTEGER,pages REAL,rating REAL,added TEXT,last_read TEXT,series_position REAL,author_name TEXT,series_name TEXT,series_key TEXT,pickup_last_read TEXT,PRIMARY KEY(g,id)) WITHOUT ROWID")
        db.exec("CREATE TABLE IF NOT EXISTS library_terms(g INTEGER,id INTEGER,kind TEXT,value TEXT,PRIMARY KEY(g,id,kind,value)) WITHOUT ROWID")
        db.exec("CREATE INDEX IF NOT EXISTS library_term_lookup ON library_terms(g,kind,value,id)")
        db.exec("CREATE TABLE IF NOT EXISTS library_members(g INTEGER,kind TEXT,value TEXT,id INTEGER,rank INTEGER,series_position REAL,PRIMARY KEY(g,kind,value,id)) WITHOUT ROWID")
        db.exec("CREATE TABLE IF NOT EXISTS library_overrides(g INTEGER,id INTEGER,status TEXT,pending INTEGER,PRIMARY KEY(g,id)) WITHOUT ROWID")
        db.exec("CREATE TABLE IF NOT EXISTS library_local(id INTEGER PRIMARY KEY) WITHOUT ROWID")
        db.exec("CREATE TABLE IF NOT EXISTS library_local_state(id INTEGER PRIMARY KEY,signature BLOB) WITHOUT ROWID")
        db.exec("CREATE INDEX IF NOT EXISTS library_member_rank ON library_members(g,kind,value,rank,id)")
        for (field in listOf("title","author","added","last_read","rating","status"))
            db.exec("CREATE INDEX IF NOT EXISTS library_index_$field ON library_index(g,$field,id)")
        for (action in listOf("UPDATE", "DELETE")) {
            db.exec("CREATE TRIGGER IF NOT EXISTS library_index_${action.lowercase()} AFTER $action ON bulk_books BEGIN DELETE FROM library_index WHERE g=old.g AND id=old.id; DELETE FROM library_terms WHERE g=old.g AND id=old.id; DELETE FROM library_overrides WHERE g=old.g AND id=old.id; END")
            db.exec("CREATE TRIGGER IF NOT EXISTS library_members_${action.lowercase()} AFTER $action ON bulk_members BEGIN DELETE FROM library_members WHERE g=old.g AND kind=old.kind AND value=old.value AND id=old.id; END")
        }
        // REPLACE deletes are not guaranteed to fire recursive triggers. Invalidate
        // before INSERT as well, so restart/resume never serves a previous value.
        db.exec("CREATE TRIGGER IF NOT EXISTS library_index_insert BEFORE INSERT ON bulk_books BEGIN DELETE FROM library_index WHERE g=new.g AND id=new.id; DELETE FROM library_terms WHERE g=new.g AND id=new.id; DELETE FROM library_overrides WHERE g=new.g AND id=new.id; END")
        db.exec("CREATE TRIGGER IF NOT EXISTS library_members_insert BEFORE INSERT ON bulk_members BEGIN DELETE FROM library_members WHERE g=new.g AND kind=new.kind AND value=new.value AND id=new.id; END")
    }
    private fun fold(v: Any?) = v?.toString()?.let(LuaValue::utf8)?.lowercase(Locale.ROOT)
    fun putMember(db: Sql,g: Long,kind: String,value: String,id: Long,context: Map<*,*>?) {
        if(kind !in setOf("smartScopeId","collectionId","libraryId","seriesId"))return
        db.exec("INSERT OR REPLACE INTO library_members VALUES(?,?,?,?,?,?)",g,kind,CacheStore.u(value),id,
            (context?.get("_booksyncRank") as? Number)?.toLong() ?: id,context?.get("seriesIndex")?.toString()?.toDoubleOrNull())
    }
    fun put(db: Sql, g: Long, owner: String, raw: Map<*, *>, override: CatalogStatusOverride?=null) {
        val id = (raw["id"] as Number).toLong()
        val row = BookOrbitLibrary.summary(owner,if(override==null)raw else raw+mapOf("readStatus" to override.status),id,null)+mapOf("status_note" to "Not synced".takeIf{override?.pending==true})
        fun first(field: String) = (row[field] as? List<*>)?.firstOrNull()
        db.exec("DELETE FROM library_terms WHERE g=? AND id=?",g,id)
        for ((kind, field) in listOf("author" to "authors","series" to "series","tags" to "tags"))
            for (value in (row[field] as? List<*>).orEmpty()) db.exec("INSERT OR IGNORE INTO library_terms VALUES(?,?,?,?)",g,id,kind,fold(value))
        val text = fold(listOf(row["title"], (row["authors"] as? List<*>)?.joinToString(" "), (row["series"] as? List<*>)?.joinToString(" ")).joinToString(" "))
        db.exec("INSERT OR REPLACE INTO library_index VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",g,id,LuaValue.encode(row),fold(row["title"]),fold(first("authors")),fold(first("series")),text,row["status"],row["want_to_read"],row["pages"],row["rating"],fold(row["added"]),fold(row["last_read"]),row["series_position"]?.toString()?.toDoubleOrNull(),first("authors")?.let {LuaValue.utf8(it.toString())},first("series")?.let {LuaValue.utf8(it.toString())},row["series_key"],fold(row["last_read"]?.takeUnless { (it as? String)?.isBlank()==true }))
    }
    /** Upgrade backfill and dirty rows are worker work. Fresh publication calls put
     * while its already-decoded manifest batch is in memory. */
    fun ensure(store: CacheStore, owner: String, g: Long) {
        val db=store.db()
        while (true) {
            val rows=db.query("SELECT b.item FROM bulk_books b LEFT JOIN library_index i ON i.g=b.g AND i.id=b.id WHERE b.g=? AND i.id IS NULL LIMIT 256",g) { it.bytes(0)!! }
            if(rows.isEmpty()) break
            store.transaction { rows.forEach { put(db,g,owner,LuaValue.parse(it) as Map<*,*>) } }
        }
        while (true) {
            val rows=db.query("SELECT m.kind,m.value,m.id,m.context FROM bulk_members m LEFT JOIN library_members i ON i.g=m.g AND i.kind=m.kind AND i.value=m.value AND i.id=m.id WHERE m.g=? AND m.kind IN ('smartScopeId','collectionId','libraryId','seriesId') AND i.id IS NULL LIMIT 256",g) {
                listOf(it.text(0),it.text(1),it.long(2),it.bytes(3))
            }
            if(rows.isEmpty()) break
            store.transaction { for(row in rows) {
                val context=(row[3] as? ByteArray)?.let(LuaValue::parse) as? Map<*,*>
                db.exec("INSERT OR REPLACE INTO library_members VALUES(?,?,?,?,?,?)",g,row[0],row[1],row[2],(context?.get("_booksyncRank") as? Number)?.toLong() ?: row[2],context?.get("seriesIndex")?.toString()?.toDoubleOrNull())
            } }
        }
    }

    private fun overrides(store: CacheStore, owner: String, g: Long, current: Map<Long,CatalogStatusOverride>) {
        val db=store.db()
        val previous=db.query("SELECT id,status,pending FROM library_overrides WHERE g=?",g){it.long(0)!! to CatalogStatusOverride(it.text(1)!!,it.long(2)==1L)}.toMap()
        for(id in previous.keys+current.keys) {
            if(previous[id]==current[id])continue
            val raw=db.query("SELECT item FROM bulk_books WHERE g=? AND id=?",g,id){it.bytes(0)!!}.firstOrNull() ?: continue
            put(db,g,owner,LuaValue.parse(raw) as Map<*,*>,current[id])
            val value=current[id]
            if(value==null)db.exec("DELETE FROM library_overrides WHERE g=? AND id=?",g,id)
            else db.exec("INSERT OR REPLACE INTO library_overrides VALUES(?,?,?,?)",g,id,value.status,value.pending)
        }
    }

    /** The file ledger is already worker-owned input. Retain only its neutral ids;
     * unchanged paints perform one scalar check, never thousands of SQL inserts. */
    private fun local(store: CacheStore, paths: Map<Long,String>?) {
        if(paths==null)return
        val digest=java.security.MessageDigest.getInstance("SHA-256")
        for(id in paths.keys.sorted())digest.update(java.nio.ByteBuffer.allocate(8).putLong(id).array())
        val signature=digest.digest()
        val db=store.db()
        val saved=db.query("SELECT signature FROM library_local_state WHERE id=1"){it.bytes(0)!!}.firstOrNull()
        if(saved?.contentEquals(signature)==true)return
        store.transaction {
            db.exec("DELETE FROM library_local")
            for(id in paths.keys)db.exec("INSERT INTO library_local VALUES(?)",id)
            db.exec("INSERT OR REPLACE INTO library_local_state VALUES(1,?)",signature)
        }
    }

    private fun decorate(id: Long, bytes: ByteArray, localPaths: Map<Long,String>?): Map<String,Any?> {
        @Suppress("UNCHECKED_CAST") val row=LuaValue.parse(bytes) as Map<String,Any?>
        val local=localPaths?.containsKey(id)
        return row+mapOf("local_path" to localPaths?.get(id),"on_device" to local,
            "available" to ((row["available"] as Map<*,*>)+mapOf("local" to (local!=null))))
    }

    /** Select headings/counts first; only the visible previews become book blobs.
     * Dot strips are scalar states and never decode another catalog record. */
    private fun groups(db: Sql, g: Long, a: Map<*,*>, f: Map<String,Any?>, where: String, args: List<Any?>, rank: String, pickup: Boolean,
                       total: Long, freshness: Map<String,Any?>, localPaths: Map<Long,String>?): Map<String,Any?> {
        val series=f["group"]=="series"
        require(series || f["group"]=="author")
        val column=if(series)"i.series_key" else "coalesce(i.author_name,'Unknown author')"
        val groupOrder=if(series)"i.series_key IS NULL,i.series,i.series_key" else "coalesce(i.author,'unknown author'),coalesce(i.series_key,'null'),min(i.id)"
        val offset=((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
        val limit=((a["limit"] as? Number)?.toInt() ?: 12).coerceIn(5,24)
        val groupLimit=(((a["group_limit"] as? Number)?.toInt() ?: limit/4).coerceIn(1,12)).coerceAtMost(limit/2)
        val preview=((a["preview"] as? Number)?.toInt() ?: 3).coerceIn(1,9)
        val grouped="$where GROUP BY $column"
        val groupTotal=db.query("SELECT count(*) FROM (SELECT 1 FROM $grouped)",*args.toTypedArray()){it.long(0)!!}.single()
        // The original grouping order uses the first catalog row's display label.
        // SQLite's single MIN aggregate chooses that same source row.
        val headings=db.query("SELECT $column,count(*),min(i.id) FROM $grouped ORDER BY $groupOrder LIMIT ? OFFSET ?",*args.toTypedArray(),groupLimit,offset) {
            it.text(0) to it.long(1)!!.toInt()
        }
        val counts=IntArray(headings.size){1}
        var remaining=limit-headings.size*2
        while(remaining>0) {
            var added=false
            for(i in headings.indices)if(remaining>0 && counts[i]<minOf(preview,headings[i].second)) {
                counts[i]++;remaining--;added=true
            }
            if(!added)break
        }
        var decodedBytes=0L
        val rows=headings.mapIndexed { index,(value,n) ->
            val query=f+mapOf("group" to "none")
            val useSeriesOrder=series && value!=null
            val field=if(useSeriesOrder)"i.series_position" else when(query["sort"]) {
                "title"->"i.title";"author"->"i.author";"last"->if(pickup)"i.pickup_last_read" else "i.last_read";"added"->"i.added";"rating"->"i.rating";"series"->"i.series_position"
                "match"->"CASE WHEN coalesce(i.title,'')=? THEN 0 WHEN instr(coalesce(i.title,''),?)=1 THEN 1 WHEN instr(coalesce(i.title,''),?)>0 THEN 2 ELSE 3 END";else->rank
            }
            val q=fold(query["q"]).orEmpty()
            val orderArgs=if(!useSeriesOrder && query["sort"]=="match")listOf(q,q,q,q,q,q)else emptyList()
            val direction=if(!useSeriesOrder && query["dir"]=="desc")"DESC" else "ASC"
            val maxBytes=((a["bytes"] as? Number)?.toInt() ?: 16384).coerceIn(256,16384)
            val selection="$where AND $column IS ? ORDER BY $field IS NULL,$field $direction,CAST(i.id AS TEXT) LIMIT ?"
            val selectedArgs=args+listOf(value)+orderArgs+listOf(counts[index])
            val lengths=db.query("SELECT length(i.body) FROM $selection",*selectedArgs.toTypedArray()){it.long(0)!!}
            decodedBytes+=lengths.sum()
            if(decodedBytes>maxBytes)return mapOf("error" to "budget","items" to emptyList<Any>())
            val books=db.query("SELECT i.id,i.body,$rank FROM $selection",*selectedArgs.toTypedArray()){
                decorate(it.long(0)!!,it.bytes(1)!!,localPaths)+mapOf("rank" to it.long(2))
            }
            val first=books.first()
            val name=if(series && value==null)"Not in a series" else LibraryFilter.group(first,f)
            val seriesId=value?.substringAfterLast(':')
            val memberCount=if(!series || value==null)0L else db.query("SELECT count(*) FROM library_members m JOIN library_index i ON i.g=m.g AND i.id=m.id WHERE m.g=? AND m.kind='seriesId' AND m.value=?",g,seriesId){it.long(0)!!}.single()
            val dots=if(series) {
                val scope=when {
                    value==null -> selection
                    memberCount>0 -> "library_index i JOIN library_members sm ON sm.g=i.g AND sm.id=i.id WHERE sm.g=? AND sm.kind='seriesId' AND sm.value=? ORDER BY sm.series_position IS NULL,sm.series_position,CAST(i.id AS TEXT) LIMIT ?"
                    else -> "library_index i WHERE i.g=? AND i.series_key=? ORDER BY i.series_position IS NULL,i.series_position,CAST(i.id AS TEXT) LIMIT ?"
                }
                val dotArgs=if(value==null)selectedArgs.dropLast(1)+listOf(24) else listOf(g,if(memberCount>0)seriesId else value,24)
                db.query("SELECT i.status FROM $scope",*dotArgs.toTypedArray()) {
                    when(it.text(0)){"finished"->"read";"reading","rereading"->"reading";else->"unread"}
                }
            } else emptyList()
            mapOf("title" to name,"series_key" to if(series)value else null,"field" to if(series)"series" else "author",
                "value" to if(series && value==null)"" else name,"count" to n,"count_text" to if(n>books.size)"All $n" else "$n ${if(n==1)"book" else "books"}",
                "partial" to (n>books.size),"dots" to dots,"dot_caption" to ("Books 1–24 of ${if(memberCount>0)memberCount else n}".takeIf{series && value!=null && maxOf(memberCount,n.toLong())>24})?.let(LuaValue::str),"books" to books.map(SeriesPresentation::row))
        }
        return mapOf("items" to rows,"row_count" to (rows.size+counts.sum()),"total" to total,"group_total" to groupTotal,"group_limit" to groupLimit,
            "offset" to offset,"next" to (offset+rows.size).takeIf{rows.isNotEmpty() && it<groupTotal},"freshness" to freshness)
    }

    fun project(store: CacheStore, owner: String, g: Long, a: Map<*,*>, kind: String?, sourceKey: Any?, localPaths: Map<Long,String>?, statusOverrides: Map<Long,CatalogStatusOverride> = emptyMap()): Map<String,Any?>? {
        val op=a["op"]
        if(op !in setOf("window","counts","library.summary","groups")) return null
        if(kind !in setOf("all","library/all","search","recently-added","author","list","collection","library","on-device","want-to-read","finished","reading","pick-back-up")) return null
        val f=(a["query"] as? Map<*,*>).orEmpty().entries.associate { it.key.toString() to it.value }.toMutableMap()
        // Series-context fields retain the existing scoped worker projection.
        ensure(store,owner,g)
        overrides(store,owner,g,statusOverrides)
        local(store,localPaths)
        val db=store.db(); val args=arrayListOf<Any?>(g);val conditions=arrayListOf("i.g=?")
        var from="library_index i"
        var rank="i.id"
        if(kind in setOf("list","collection","library")) {
            val id=BookOrbitLibrary.id(owner,kind!!,sourceKey) ?: return mapOf("error" to "missing")
            val section=mapOf("list" to "smart-scopes","collection" to "collections","library" to "libraries")[kind]!!
            if(db.query("SELECT 1 FROM bulk_sections WHERE g=? AND section=? AND id=? LIMIT 1",g,section,id.toString()){true}.isEmpty()) return mapOf("error" to "missing")
            val member=mapOf("list" to "smartScopeId","collection" to "collectionId","library" to "libraryId")[kind]!!
            from+=" JOIN library_members m ON m.g=i.g AND m.id=i.id AND m.kind=? AND m.value=?"
            args.add(0,member);args.add(1,id.toString());rank="m.rank"
        }
        when(kind) {
            "author" -> {conditions.add("EXISTS(SELECT 1 FROM library_terms t WHERE t.g=i.g AND t.id=i.id AND t.kind='author' AND t.value=?)");args.add(fold(sourceKey))}
            "want-to-read" -> f["wtr"]=true
            "finished" -> conditions.add("i.status='finished'")
            "on-device" -> conditions.add("EXISTS(SELECT 1 FROM library_local l WHERE l.id=i.id)")
            "reading","pick-back-up" -> {
                conditions.add("i.status IN ('reading','rereading')")
                if(f["sort"]==null){f["sort"]="last";f["dir"]=if(kind=="reading")"desc" else "asc"}
                if(a["exclude_current"]==true || kind=="pick-back-up") {
                    val current=db.query("SELECT id FROM library_index WHERE g=? AND status IN ('reading','rereading') ORDER BY last_read IS NULL,last_read DESC,CAST(id AS TEXT) LIMIT 1",g){it.long(0)!!}.firstOrNull()
                    if(current!=null){conditions.add("i.id<>?");args.add(current)}
                }
            }
            "recently-added" -> if(f["sort"]==null){ f["sort"]="added";f["dir"]="desc" }
            "search" -> if(f["sort"]==null)f["sort"]="match"
        }
        val show=f["show"] ?: "all"
        if(f["where"] in setOf("on-device","server-only"))conditions.add((if(f["where"]=="server-only")"NOT " else "")+"EXISTS(SELECT 1 FROM library_local l WHERE l.id=i.id)")
        if(show=="want-to-read" || f["wtr"]==true) conditions.add("i.wtr=1")
        if(show !in setOf("all","want-to-read")) {
            if(show=="reading") conditions.add("i.status IN ('reading','rereading')")
            else { conditions.add("i.status=?");args.add(show) }
        }
        if(f["without_series"]==true)conditions.add("NOT EXISTS(SELECT 1 FROM library_terms t WHERE t.g=i.g AND t.id=i.id AND t.kind='series')")
        for(field in listOf("author","series","tags")) {
            val wanted=(f[field] as? List<*>).orEmpty()
            if(wanted.isNotEmpty()) {conditions.add("EXISTS(SELECT 1 FROM library_terms t WHERE t.g=i.g AND t.id=i.id AND t.kind=? AND t.value IN (${wanted.joinToString(","){"?"}}))");args.add(field);args.addAll(wanted.map(::fold))}
        }
        for((key,col) in listOf("length" to "pages","rating" to "rating","added" to "added")) {
            val range=(f[key] ?: if(key=="length")f["len"] else null) as? Map<*,*> ?: continue
            conditions.add("i.$col IS NOT NULL")
            for((bound,sign) in listOf("min" to ">=","max" to "<=")) range[bound]?.let {conditions.add("i.$col$sign?");args.add(if(key=="added")fold(it) else it)}
        }
        val q=fold(f["q"]).orEmpty()
        for(token in q.split(Regex("\\s+")).filter(String::isNotEmpty)) {conditions.add("instr(i.search,?)>0");args.add(token)}
        val where="${from} WHERE ${conditions.joinToString(" AND ")}"
        val total=db.query("SELECT count(*) FROM $where",*args.toTypedArray()){it.long(0)!!}.single()
        val freshness=mapOf("saved" to true,"generation" to store.meta("bulk_active"),"origin" to "cached-remote","at" to store.meta("bulk_at")?.toLongOrNull())
        if(op=="groups") return groups(db,g,a,f,where,args,rank,kind=="pick-back-up",total,freshness,localPaths)
        if(op=="counts") {
            val counts=db.query("SELECT i.status,count(*) FROM $where GROUP BY i.status",*args.toTypedArray()){it.text(0)!! to it.long(1)!!}.toMap()
            return mapOf("total" to total,"statuses" to counts,"freshness" to freshness)
        }
        if(op=="library.summary") {
            val complete=store.meta("bulk_complete")?.toLongOrNull()==g
            val roots=if(!complete)emptyMap()else db.query("SELECT section,count(*) FROM bulk_sections WHERE g=? GROUP BY section",g){it.text(0)!! to it.long(1)!!}.toMap()
            val browse=mapOf("complete" to complete)+listOf("libraries","authors","series","collections","lists").associateWith { if(!complete)null else roots[if(it=="lists")"smart-scopes" else it] ?: 0L }
            val reading=db.query("SELECT count(*) FROM $where AND i.status IN ('reading','rereading')",*args.toTypedArray()){it.long(0)!!}.single()
            val onDevice=if(localPaths==null)0L else db.query("SELECT count(*) FROM $where AND EXISTS(SELECT 1 FROM library_local l WHERE l.id=i.id)",*args.toTypedArray()){it.long(0)!!}.single()
            return mapOf("total" to total,"in_progress" to reading,"on_device" to onDevice,"browse" to browse,"coverage" to if(complete)"Saved catalog indexes" else "Catalog indexes updating","freshness" to freshness)
        }
        val descending=f["dir"]=="desc";val direction=if(descending)"DESC" else "ASC"
        val field=when(f["sort"]){"title"->"i.title";"author"->"i.author";"last"->if(kind=="pick-back-up")"i.pickup_last_read" else "i.last_read";"added"->"i.added";"rating"->"i.rating";"series"->"i.series_position";"match"->"CASE WHEN coalesce(i.title,'')=? THEN 0 WHEN instr(coalesce(i.title,''),?)=1 THEN 1 WHEN instr(coalesce(i.title,''),?)>0 THEN 2 ELSE 3 END";else->rank}
        val orderArgs=if(f["sort"]=="match") listOf(q,q,q,q,q,q) else emptyList()
        val grouped=when(f["group"]){"author"->"coalesce(i.author,'unknown author'),";"series"->"coalesce(i.series,'no series'),";else->""}
        val offset=((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
        val limit=((a["limit"] as? Number)?.toInt() ?: 24).coerceIn(1,24)
        val maxBytes=((a["bytes"] as? Number)?.toInt() ?: 16384).coerceIn(256,16384)
        val lengths=db.query("SELECT length(i.body) FROM $where ORDER BY $grouped$field IS NULL,$field $direction,CAST(i.id AS TEXT) LIMIT ? OFFSET ?",*args.toTypedArray(),*orderArgs.toTypedArray(),limit,offset){it.long(0)!!}
        if(lengths.sum()>maxBytes)return mapOf("error" to "budget","items" to emptyList<Any>())
        // Check length before JDBC/Android returns a blob to the worker decoder.
        val items=db.query("SELECT i.id,CASE WHEN length(i.body)<=? THEN i.body END,$rank FROM $where ORDER BY $grouped$field IS NULL,$field $direction,CAST(i.id AS TEXT) LIMIT ? OFFSET ?",maxBytes,*args.toTypedArray(),*orderArgs.toTypedArray(),limit,offset){
            val row=decorate(it.long(0)!!,it.bytes(1)!!,localPaths)
            val pickup=if(kind=="pick-back-up" && (row["last_read"]==null || (row["last_read"] as? String)?.isBlank()==true))
                mapOf("last_read" to null,"status_note" to ((row["status_note"] as? String)?.let { note->"$note; last read unknown" } ?: "Last read unknown")) else emptyMap()
            row+pickup+mapOf("group" to LibraryFilter.group(row,f),"rank" to it.long(2))
        }
        return mapOf("items" to items,"total" to total,"offset" to offset,"next" to (offset+items.size).takeIf{it<total},"freshness" to freshness,"local_coverage" to if(localPaths==null)"not-saved" else "tracked-files","empty" to "No books".takeIf{total==0L})
    }
}
