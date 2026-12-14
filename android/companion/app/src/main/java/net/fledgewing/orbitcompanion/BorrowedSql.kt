// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import java.io.File

/**
 * Read-only access to KOReader's own databases (reading statistics, vocabulary builder) from this
 * process. KOReader opens them in WAL mode without a busy handler, one connection per call.
 * A short-lived connection here makes this process the first or last connection to the WAL
 * database often: SQLite then recovers or checkpoints under an exclusive lock, and a KOReader
 * open in that window fails at once with "database is locked" (the statistics plugin then
 * does not start for that book). One long-lived connection per file keeps this process out of
 * those windows: KOReader's own reads and commits never wait on it.
 *
 * Handles from [open] never close the shared connection. Statements are serialized (Android's
 * read-only connection pool has one connection anyway); no transaction is ever held between
 * statements, so KOReader's checkpoints proceed. A replaced file (another inode) or a failed
 * statement reopens on the next read.
 */
object BorrowedSql {
    private val readers = BorrowedReaders({ AndroidSql(it, readOnly = true) }) { file ->
        try { android.system.Os.stat(file.path).let { it.st_dev to it.st_ino } } catch (e: android.system.ErrnoException) { null }
    }

    fun open(file: File): Sql = readers.open(file)
}

/** [BorrowedSql]'s cache, over any opener and file identity (null: the file is missing). */
class BorrowedReaders(private val connect: (File) -> Sql, private val identity: (File) -> Any?) {
    private class Held(val identity: Any, val sql: Sql)
    private val held = HashMap<String, Held>()

    fun open(file: File): Sql = Handle(file)

    private fun <T> use(file: File, block: (Sql) -> T): T = synchronized(this) {
        val key = file.absolutePath
        val id = identity(file)
        held[key]?.takeIf { it.identity != id }?.let { drop(key, it) }
        val current = held[key] ?: run {
            val sql = connect(file)
            // No identity (missing or unstattable): answer once, keep nothing.
            if (id == null) return@synchronized try { block(sql) } finally { sql.close() }
            Held(id, sql).also { held[key] = it }
        }
        try { block(current.sql) } catch (e: Exception) { drop(key, current); throw e }
    }

    private fun drop(key: String, h: Held) {
        if (held[key] === h) held.remove(key)
        runCatching { h.sql.close() }
    }

    private inner class Handle(private val file: File) : Sql {
        override fun exec(sql: String, vararg args: Any?) {
            // BEGIN IMMEDIATE/EXCLUSIVE fails on a read-only connection ("attempt to write a
            // readonly database"); any BEGIN would hold a snapshot past this statement.
            if (TRANSACTION.containsMatchIn(sql)) throw UnsupportedOperationException(READ_ONE)
            use(file) { it.exec(sql, *args) }
        }
        override fun <T> query(sql: String, vararg args: Any?, row: (Sql.Row) -> T): List<T> =
            use(file) { it.query(sql, *args, row = row) }
        override fun <T> transaction(block: () -> T): T = throw UnsupportedOperationException(READ_ONE)
        override fun close() {}
    }

    private companion object {
        const val READ_ONE = "borrowed KOReader databases are read one statement at a time"
        val TRANSACTION = Regex("""^\s*(BEGIN|SAVEPOINT)\b""", RegexOption.IGNORE_CASE)
    }
}
