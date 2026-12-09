// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import android.os.Environment
import net.fledgewing.orbitcompanion.*
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.nio.file.Files

/** Position capture uses the companion's default book policy, not a test override. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk=[34])
class BookOrbitSyncPlacesTest {
    private fun sync(settings: File, sql: JdbcSql) = BookOrbitSync(settings, { _, _ -> error("capture never uses the network") }, sql, ::JdbcSql)

    @Test fun aBookInSharedStorageBooksIsCaptured() {
        val external = Environment.getExternalStorageDirectory()
        val settings = File(external, "koreader/settings").apply { mkdirs() }
        val book = File(external, "Books/001 Fixture.epub").apply { parentFile!!.mkdirs(); writeText("fixture book bytes") }
        val journal = Files.createTempDirectory("sync-places").toFile()
        try {
            JdbcSql(File(journal, "journal.db")).use { sql ->
                val (digest, snapshot) = sync(settings, sql).capture(mapOf("path" to book.path, "percentage" to .25, "position" to "/body/p[3]"))
                assertEquals(CatalogWorkflow.partial(book), digest)
                assertEquals(book.path, (LuaValue.parse(snapshot) as Map<*, *>)["file"])
            }
        } finally { book.delete(); journal.deleteRecursively() }
    }

    @Test fun aBookOutsideSharedStorageIsRefused() {
        val outside = Files.createTempDirectory("outside-storage").toFile()
        val book = File(outside, "book.epub").apply { writeText("fixture book bytes") }
        try {
            JdbcSql(File(outside, "journal.db")).use { sql ->
                try { sync(File(Environment.getExternalStorageDirectory(), "koreader/settings"), sql).capture(mapOf("path" to book.path)); fail("outside book accepted") }
                catch (_: IllegalArgumentException) {}
            }
        } finally { outside.deleteRecursively() }
    }
}
