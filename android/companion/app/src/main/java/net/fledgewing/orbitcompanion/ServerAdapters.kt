package net.fledgewing.orbitcompanion

import android.content.Context
import net.fledgewing.orbitcompanion.server.bookorbit.AccountHttp
import net.fledgewing.orbitcompanion.server.bookorbit.BookOrbitAccount
import net.fledgewing.orbitcompanion.server.bookorbit.BookOrbitServerAdapter
import net.fledgewing.orbitcompanion.server.bookorbit.ConnectorHttp
import net.fledgewing.orbitcompanion.server.bookorbit.ServerCredentials
import net.fledgewing.orbitcompanion.server.bookorbit.AdapterWorker
import net.fledgewing.orbitcompanion.server.bookorbit.BookOrbitCovers
import net.fledgewing.orbitcompanion.server.bookorbit.BookOrbitProjection
import net.fledgewing.orbitcompanion.server.bookorbit.BookOrbitLibrary
import net.fledgewing.orbitcompanion.server.bookorbit.CacheStore
import net.fledgewing.orbitcompanion.server.bookorbit.ConnectorPlugin
import net.fledgewing.orbitcompanion.server.bookorbit.LegacyLoginAdoption
import net.fledgewing.orbitcompanion.server.bookorbit.SleepChoicesProjection

/** The only production composition root allowed to import an implementation. */
object ServerAdapters {
    private val registry = AdapterRegistry(listOf(
        "bookorbit" to { store, clock -> BookOrbitProjection(store as CacheStore, clock.clock, clock.fallbackReadingStats ?: { owner -> LibraryAccount.fallbackReadingStats(owner) ?: BookOrbitLibrary.readingStats(store) }, clock.accountState, clock.accountStats) },
    ))
    fun forStore(store: ProjectionStore, id: String = "bookorbit", clock: () -> Long = { System.currentTimeMillis()/1000 },
        fallbackReadingStats: ((String) -> RemoteReadingStats?)? = null,
        accountState: () -> Map<String, Any?> = LibraryAccount::state,
        accountStats: (String) -> Map<*, *>? = LibraryAccount::stats): ServerAdapter =
        registry.create(id, store, ProjectionContext(clock, fallbackReadingStats, accountState, accountStats))
    fun session(ctx: Context, id: String = "bookorbit"): ServerAdapter {
        require(id == "bookorbit") { "unknown adapter" }
        val credentials = ServerCredentials(EncryptedAccountVault.android(ctx))
        val external = android.os.Environment.getExternalStorageDirectory()
        val adopt = { LegacyLoginAdoption.run(credentials,
            java.io.File(external, "koreader/settings.reader.lua"), java.io.File(external, "koreader/settings/opds.lua")) }
        adopt()
        val account = BookOrbitAccount(credentials.accountVault, AccountHttp, setupOnSignIn = { false })
        return BookOrbitServerAdapter(credentials, account, ConnectorHttp,
            legacyAccount = { net.fledgewing.orbitcompanion.server.bookorbit.LegacyCoverSource.read(
                java.io.File(android.os.Environment.getExternalStorageDirectory(),"koreader/settings.reader.lua")) },
            actionJob = { creds,owner,action,args,done -> AdapterWorker.catalogAction(ctx,creds,owner,action,args,done) },
            catalogJob = { creds,owner,action,manual,done -> AdapterWorker.catalogControl(ctx,creds,owner,action,manual,done) },
            coverReferenceJob = { creds, owner, reference, refresh, done ->
                AdapterWorker.acquireCoverReference(ctx,creds,owner,reference,refresh,done)
            }, coverJob = { creds, owner, key, done -> AdapterWorker.acquireCover(ctx,creds,owner,key,done) },
            localFileReference = { owner, document -> BookOrbitLibrary.localFileReference(Worker.root(), owner, document) }).also { adapter ->
                adapter.refreshLogins = adopt
                adapter.cachedCatalogOwner = { projectionStore(Worker.root()).use { it.meta("owner") } }
            }
    }
    fun projectionStore(root: java.io.File): ProjectionStore = CacheStore(root)
    val cachedLists: CachedListProjection get() = SleepChoicesProjection
    val connector: ConnectorInstaller get() = ConnectorPlugin
    val runtime: ServerRuntime get() = AdapterWorker
    val covers: CoverService get() = BookOrbitCovers
}

data class ProjectionContext(val clock: () -> Long = { System.currentTimeMillis()/1000 },
    val fallbackReadingStats: ((String) -> RemoteReadingStats?)? = null,
    val accountState: () -> Map<String, Any?> = { mapOf("signedIn" to false) },
    val accountStats: (String) -> Map<*, *>? = { null })

typealias AdapterFactory = (ProjectionStore, ProjectionContext) -> ServerAdapter

/** The same registry serves production factories and independent contract-test adapters. */
class AdapterRegistry(factories: List<Pair<String, AdapterFactory>>) {
    private val entries = factories.toMap()
    init { require(entries.size == factories.size); require(entries.keys.none { it.isBlank() }) }
    fun create(id: String, store: ProjectionStore, clock: ProjectionContext = ProjectionContext()): ServerAdapter =
        requireNotNull(entries[id]) { "unknown adapter" }(store, clock).also { require(it.id == id) { "adapter identity mismatch" } }
}
