// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import java.io.File
import java.time.LocalDate
import java.time.temporal.ChronoUnit

/** Borrow KOReader's existing statistics read-only, on the companion worker. Never flush the reader. */
object ReaderBookStats {
    fun read(root: File, entry: Map<*, *>?, now: Long = System.currentTimeMillis()/1000, open: (File) -> Sql = { AndroidSql(it, readOnly = true) }): Map<String, Any?> {
        val missing = mapOf("available" to false)
        val md5 = (entry?.get("md5") as? String)?.takeIf { Regex("[0-9a-f]{32}").matches(it) } ?: return missing
        val stats = File(root.parentFile, "statistics.sqlite3")
        if (!stats.isFile) return missing
        return runCatching {
            open(stats).use { db ->
                // KOReader 9192014d statistics.koplugin/main.lua:1527-1538
                // uses page_stat for full lifetime totals and the first read date.
                // Older/imported databases may retain only book totals or raw visits.
                val columns=db.query("PRAGMA table_info(book)") { it.text(1) }.toSet()
                val timeColumn=if("total_read_time" in columns) "total_read_time" else "0"
                val pagesColumn=if("total_read_pages" in columns) "total_read_pages" else "0"
                val book=db.query("SELECT COUNT(*),SUM($timeColumn),SUM($pagesColumn) FROM book WHERE md5=?",md5) {
                    Triple(it.long(0) ?: 0,it.long(1) ?: 0,it.long(2) ?: 0)
                }.single()
                if(book.first==0L) return@use missing
                var visits:Triple<Long,Long,String?>?=null
                for(table in listOf("page_stat","page_stat_data")) {
                    visits=runCatching { db.query("""SELECT COUNT(DISTINCT p.page),SUM(MAX(0,p.duration)),
                        date(MIN(p.start_time),'unixepoch','localtime') FROM $table p
                        JOIN book b ON b.id=p.id_book WHERE b.md5=? AND p.start_time>0 AND p.duration>0""",md5) {
                        Triple(it.long(0) ?: 0,it.long(1) ?: 0,it.text(2))
                    }.single() }.getOrNull()
                    if(visits?.third!=null) break
                }
                val first=visits?.third
                val finished=finishDay(entry)
                val days=if(first!=null && finished!=null) runCatching {
                    ChronoUnit.DAYS.between(LocalDate.parse(first),LocalDate.parse(finished)).takeIf { it>=0 }?.plus(1)
                }.getOrNull() else null
                mapOf("available" to true,"pages_read" to maxOf(visits?.first ?: 0,book.third),
                    "reading_seconds" to maxOf(visits?.second ?: 0,book.second),"days_start_to_finish" to days,
                    "started_date" to first,"started" to first?.let { LuaValue.str(LocalDate.parse(it).format(
                        java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy",java.util.Locale.getDefault()))) },
                    "started_days" to first?.let { ChronoUnit.DAYS.between(LocalDate.parse(it),
                        java.time.Instant.ofEpochSecond(now).atZone(java.time.ZoneId.systemDefault()).toLocalDate()).takeIf { n -> n>=0 } })
            }
        }.getOrDefault(missing)
    }
    /** Open-document identity wins even when no catalog row/sidecar has been indexed. */
    fun forReader(root:File,md5:Any?,projected:Map<String,Any?>,now:Long,
                  open:(File)->Sql={AndroidSql(it,readOnly=true)}):Map<String,Any?> {
        val stats=read(root,mapOf("md5" to md5),now,open)
        if(stats["available"]!=true) return projected
        val row=((projected["items"] as? List<*>)?.firstOrNull() as? Map<*,*>).orEmpty()
            .entries.associate { it.key.toString() to it.value }
        val fallback=(row["stats"] as? Map<*,*>).orEmpty().entries.associate { it.key.toString() to it.value }
        return (projected-"error")+mapOf("items" to listOf(row+mapOf("stats" to (fallback+stats.filterValues { it!=null }))),
            "freshness" to mapOf("saved" to true,"origin" to "local-reader"))
    }
    private fun finishDay(entry: Map<*, *>?): String? {
        val path = (entry?.get("path") as? String)?.let(LuaValue::utf8) ?: return null
        val book = File(path)
        val sidecar = File(book.parentFile, "${book.nameWithoutExtension}.sdr/metadata.${book.extension}.lua")
        if (!sidecar.isFile || sidecar.length() > 1024 * 1024) return null
        // KOReader util.writeToFile(..., lua_dofile_ready=true): one comment + return.
        val literal = sidecar.readText().replaceFirst(Regex("\\A(?:--[^\\n]*\\n)?\\s*return\\s+"), "")
        val data = LuaValue.parse(literal.toByteArray(Charsets.UTF_8)) as? Map<*, *> ?: return null
        val summary = data["summary"] as? Map<*, *> ?: return null
        return (summary["modified"] as? String)?.takeIf { summary["status"] == "complete" }
    }
}
