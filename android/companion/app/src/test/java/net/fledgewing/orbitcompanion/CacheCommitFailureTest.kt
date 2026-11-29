package net.fledgewing.orbitcompanion

import android.database.sqlite.SQLiteDatabaseLockedException
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.SQLiteMode
import java.nio.file.Files

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@SQLiteMode(SQLiteMode.Mode.NATIVE)
class CacheCommitFailureTest {
    @Test fun busyLegacyRetirementCannotPoisonTheNextStorageOrResume() {
        val root = Files.createTempDirectory("cache-busy-commit").toFile()
        val worker = CacheWorker(root, { _, _, _, _ -> CacheWorker.Reply(0) }, log = {}, openSql = { AndroidSql(it, wal = false) })
        val store = worker.store
        try {
            store.setMeta("bulk_active", 1L)
            store.db().exec("INSERT INTO lists(identity,total) VALUES ('legacy',1)")
            AndroidSql(store.file, wal = false).use { reader ->
                reader.exec("/* snapshot */ BEGIN DEFERRED")
                reader.query("SELECT count(*) FROM lists") { it.long(0) }
                try {
                    worker.storage(CacheWorker.StorageAsk("locked retirement", null, null, false))
                    fail("reader must block COMMIT")
                } catch (_: SQLiteDatabaseLockedException) {
                    // Android unwinds its session even though native COMMIT left a transaction.
                } finally { reader.exec("/* snapshot */ ROLLBACK") }
            }
            // This is the entry path that failed with 'cannot start a transaction within a transaction'.
            worker.storage(CacheWorker.StorageAsk("before refresh", null, null, false))
            assertEquals(0L, store.db().query("SELECT count(*) FROM lists") { it.long(0) }.single())
            store.transaction { store.setMeta("resumed", true) }
            assertEquals("1", store.meta("resumed"))
        } finally { store.close(); root.deleteRecursively() }
    }
}
