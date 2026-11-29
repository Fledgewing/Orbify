package net.fledgewing.orbitcompanion

import net.fledgewing.orbitcompanion.server.bookorbit.CacheStore
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.SQLiteMode
import java.io.File
import java.nio.file.Files
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Native Android SQLite writer + the actual Lua plugin reader, in separate OS processes. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@SQLiteMode(SQLiteMode.Mode.NATIVE)
class CacheContentionTest {
    @Test fun readerSnapshotDoesNotBlockPageCommitsAndFreshReadsSeeCommittedPages() {
        val root = Files.createTempDirectory("cache-contention").toFile()
        val repo = File("../../..").canonicalFile
        val replies = Executors.newSingleThreadExecutor()
        var reader: Process? = null
        try {
            CacheStore(root, {}).use { store ->
                store.db().exec("INSERT INTO cover_keep VALUES ('old')")
                reader = ProcessBuilder("luajit", File(repo, "android/koreader/test/cache_contention_reader.lua").path, repo.path, root.path)
                    .redirectError(ProcessBuilder.Redirect.INHERIT).start()
                val input = reader!!.outputStream.bufferedWriter()
                val output = reader!!.inputStream.bufferedReader()
                fun command(cmd: String, expected: String) {
                    input.write("$cmd\n"); input.flush()
                    assertEquals(expected, replies.submit<String> { output.readLine() }.get(10, TimeUnit.SECONDS))
                }
                command("hold", "held")
                // TRUNCATE fails here with SQLITE_BUSY: the other process owns a read snapshot.
                // WAL must commit without waiting for that snapshot to finish.
                store.transaction { store.db().exec("INSERT INTO cover_keep VALUES ('new')") }
                command("release", "released")
                repeat(100) { page ->
                    store.transaction {
                        store.setMeta("page", page)
                        command("read", "read") // readers also proceed during an uncommitted write
                    }
                    command("read", "read")
                }
                assertEquals("wal", store.db().pragma("journal_mode"))
                assertEquals("2500", store.db().pragma("busy_timeout"))
                input.close()
                assertTrue(reader!!.waitFor(10, TimeUnit.SECONDS))
                assertEquals(0, reader!!.exitValue())
            }
        } finally { reader?.destroyForcibly(); replies.shutdownNow(); root.deleteRecursively() }
    }
}
