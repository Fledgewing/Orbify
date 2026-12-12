package net.fledgewing.orbitcompanion

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.io.File
import java.util.concurrent.Executors

/** BookSync's neutral server interface. One private worker owns all three logins and transport. */
object LibraryAccount {
    const val OPEN = "${Contract.PACKAGE}.call.ACCOUNT_OPEN"
    const val STATE = "${Contract.PACKAGE}.call.SERVER_STATE"
    private val queue = Executors.newSingleThreadExecutor { r -> Thread(r, "booksync-server").apply { isDaemon = true } }
    // Sign-in, sign-out, login edits and identity reloads have their own lane: they never wait
    // behind sync activation, catalog or recommendation work on [queue] (preview 91 queued a
    // sign-in behind a lifecycle import that did not finish for minutes).
    private val accountLane = Executors.newSingleThreadExecutor { r -> Thread(r, "booksync-account").apply { isDaemon = true } }
    private val adapterLock = Any()
    private val publishLock = Any()
    // Cached publication context is readable on the writer without constructing UI dispatch.
    private val main by lazy { Handler(Looper.getMainLooper()) }
    @Volatile private var adapter: ServerAdapter? = null
    @Volatile private var syncOwner: SyncOwner? = null
    private var syncRetryScheduled=false
    private fun syncOwner(ctx: Context): SyncOwner = syncOwner ?: SyncOwner(
        LifecycleQueue(AndroidSql(File(ctx.filesDir,"sync-journal.db"))),
        File(android.os.Environment.getExternalStorageDirectory(),"koreader/settings")).also { syncOwner=it }
    private fun retrySync(ctx: Context) {
        val owner=syncOwner ?: return
        val a=adapter ?: return
        if(syncRetryScheduled || !owner.needsRetry(a)) return
        syncRetryScheduled=true
        main.postDelayed({ queue.execute {
            syncRetryScheduled=false
            runCatching { if(owner.needsRetry(a)) owner.drain(a) }
            retrySync(ctx)
        } },60000)
    }
    fun positionPreview(args: Map<*, *>): Map<String,Any?> {
        val a=adapter ?: return mapOf("pending" to true)
        return syncOwner?.preview(a.id,published.positionOwner,args) ?: mapOf("pending" to true)
    }
    private class Published(val state: Map<String, Any?> = emptyMap(), val owner: String? = null, val stats: Map<*, *>? = null, val fallback: RemoteReadingStats? = null, val positionOwner: String? = null)
    @Volatile private var published = Published()
    @Volatile private var loaded = false
    private var nextRefreshAt = 0L
    private fun adapter(ctx: Context): ServerAdapter = adapter ?: synchronized(adapterLock) {
        adapter ?: ServerAdapters.session(ctx).also { adapter = it }
    }
    fun state(): Map<String, Any?> = published.state
    fun owner(): String? = published.owner
    fun stats(owner: String): Map<*, *>? = published.let { if (owner == it.owner) it.stats else null }
    fun fallbackReadingStats(owner: String): RemoteReadingStats? = published.let { if (owner == it.owner) it.fallback else null }
    fun ready() = loaded
    fun initialize(ctx: Context, done: () -> Unit = {}) {
        if (loaded) { main.post(done); return }
        val app = ctx.applicationContext
        accountLane.execute {
            try { if (!loaded) { publish(adapter(app)); loaded = true; queue.execute { runCatching { syncOwner(app).restorePreviews(adapter(app)) } } } }
            catch (_: Exception) { published = Published() }
            finally { main.post(done) }
        }
    }
    fun refreshIdentity(ctx: Context) {
        val app=ctx.applicationContext
        loaded=false
        accountLane.execute {
            try { publish(adapter(app)); loaded=true }
            catch(_: Exception) { published=Published(); loaded=true }
        }
    }
    // Both lanes publish; reading and storing together keeps the newest identity last.
    private fun publish(a: ServerAdapter) = synchronized(publishLock) {
        val state = a.state(); val owner = a.owner()
        require(LuaValue.encode(state).size <= 16384)
        published = Published(state, owner, owner?.let(a::stats),a.fallbackReadingStats(),a.positionOwner())
    }
    private fun command(ctx: Context, work: (ServerAdapter) -> Unit, done: (String?) -> Unit, cleanup: () -> Unit = {}, invalidate: Boolean = true,
        current: () -> Boolean = { true }, label: String = "command", lane: java.util.concurrent.Executor = queue, begin: () -> Unit = {}) {
        val app = ctx.applicationContext
        if (label != "command") OLog.i("server.$label queued")
        val queued = System.nanoTime()
        lane.execute {
            val start = System.nanoTime()
            begin()
            if (label != "command") OLog.i("server.$label started waited ms=${(start-queued)/1_000_000}")
            var error: String? = null
            var cause = ""
            try { if (current()) work(adapter(app)) else error = "timeout" } catch (e: ServerFailure) { error = e.kind }
            catch (_: IllegalArgumentException) { error = "invalid" }
            catch (e: Exception) { error = "unavailable"; cause = " cause=${e.javaClass.simpleName}" }
            finally { cleanup(); if (lane === queue) runCatching { retrySync(app) } }
            runCatching { adapter?.let(::publish) }.onFailure { published = Published(); error = "unavailable" }
            if (invalidate) Worker.accountChanged(app)
            // Outcome class only: a neutral kind (ok, unauthorized, http-503…), never an entry.
            if (label != "command") OLog.i("server.$label outcome=${error ?: "ok"}$cause")
            OLog.i("server.command ms=${(System.nanoTime()-start)/1_000_000}")
            main.post { done(error) }
        }
    }
    fun signIn(ctx: Context, server: String, username: String, password: CharArray, done: (String?) -> Unit) =
        signInIfCurrent(ctx,server,username,password,done) { true }
    internal fun signInIfCurrent(ctx: Context, server: String, username: String, password: CharArray, done: (String?) -> Unit,
        current: () -> Boolean) =
        command(ctx, { it.signIn(server,username,password) }, done, { password.fill('\u0000') }, current = current, label = "account.signIn", lane = accountLane)
    fun signOut(ctx: Context, done: (String?) -> Unit) = command(ctx, { it.signOut() }, done, lane = accountLane)
    fun setLogin(ctx: Context, kind: String, server: String, username: String, secret: CharArray, derivedKey: Boolean, done: (String?) -> Unit) =
        command(ctx, { it.setLogin(kind,server,username,secret,derivedKey) }, done, { secret.fill('\u0000') }, lane = accountLane)
    fun removeLogin(ctx: Context, kind: String, done: (String?) -> Unit) = command(ctx, { it.removeLogin(kind) }, done, lane = accountLane)
    fun useAccountLogin(ctx: Context, kind: String, done: (String?) -> Unit) = command(ctx, { it.useAccountLogin(kind) }, done, lane = accountLane)
    fun position(ctx: Context, document: String, update: Map<String,Any?>? = null, done: (Map<String,Any?>?,String?) -> Unit) {
        var result: Map<String,Any?>? = null
        // Writes go through the same owner/policy journal as lifecycle captures.
        command(ctx, { result = if(update==null) it.position(document,null) else syncOwner(ctx.applicationContext).write(it,document,update) }, { done(result,it) }, invalidate = false)
    }
    private val activation = Coalescer<Map<*, *>, Pair<Map<String,Any?>?,String?>>()
    fun sync(ctx: Context, op: String, args: Map<*, *>, done: (Map<String,Any?>?,String?)->Unit) {
        var result: Map<String,Any?>?=null
        if (op=="sync.activate") {
            // Every reader start, resume and network-up asks again; requests still waiting on the
            // queue join one activation with the newest reader epoch instead of each importing.
            if (!activation.offer(args) { done(it.first,it.second) }) return
            var latest: Map<*, *> = args
            var waiters: List<(Pair<Map<String,Any?>?,String?>) -> Unit> = emptyList()
            command(ctx,{ result=syncOwner(ctx.applicationContext).command(it,op,latest) },{ e -> waiters.forEach { w -> w(result to e) } },
                invalidate=false, begin={ activation.take().let { latest=it.first; waiters=it.second } })
            return
        }
        command(ctx,{ result=syncOwner(ctx.applicationContext).command(it,op,args) },{ done(result,it) },invalidate=false)
    }
    fun catalog(ctx: Context, page: Int = 1, limit: Int = 24, done: (Map<String,Any?>?,String?) -> Unit) {
        var result: Map<String,Any?>? = null
        command(ctx, { result = it.catalog(page,limit) }, { done(result,it) }, invalidate = false)
    }
    fun recommendedSettings(ctx:Context,args:Map<*,*>,done:(Map<String,Any?>?,String?)->Unit) {
        val app=ctx.applicationContext
        queue.execute {
            val start=System.nanoTime()
            val result=runCatching {
                val definitions=adapter(app).recommendedSettings()
                if(args["definitions"]==true) mapOf("items" to RecommendationPlan.preparedDefinitions(definitions)) else {
                    val result=RecommendationPlan.evaluate(definitions,args)
                    val destination=java.io.File(android.os.Environment.getExternalStorageDirectory(),"koreader/settings/orbit-recommended.json")
                    destination.parentFile?.mkdirs()
                    val tmp=java.io.File(destination.path+".new")
                    val rows=(result["items"] as? List<*>).orEmpty().map { raw ->
                        val row=raw as Map<*,*>;row.filterKeys { it in setOf("id","label","state","yours","orbit","was","reason") }
                    }
                    tmp.writeText(org.json.JSONObject(mapOf("v" to 1,"at" to System.currentTimeMillis(),"items" to rows)).toString())
                    check(tmp.renameTo(destination));result
                }
            }
            OLog.i("library.recommendations ms=${(System.nanoTime()-start)/1_000_000}")
            main.post { result.fold({done(it,null)},{done(null,"unavailable")}) }
        }
    }
    @Volatile private var statusRetryOwner:String?=null
    @Synchronized private fun retryStatus(ctx:Context,owner:String,delay:Long) {
        if(statusRetryOwner!=null || published.owner!=owner) return
        statusRetryOwner=owner
        main.postDelayed({
            synchronized(this) { statusRetryOwner=null }
            if(published.owner==owner) catalogAction(ctx,owner,"finish.drain",mapOf("manual" to false)) { _,_-> }
        },delay)
    }
    fun catalogAction(ctx: Context, owner: String, action: String, args: Map<*,*>, done: (Map<String,Any?>?,String?) -> Unit) {
        val app=ctx.applicationContext
        queue.execute {
            val a=adapter(app)
            fun fail(error:String) {
                if(action=="finish.drain" && error !in setOf("canceled","unauthorized","unsupported") && a.positionOwner()==owner) retryStatus(app,owner,60000)
                main.post { done(null,error) }
            }
            fun deliver() = a.catalogAction(owner,action,if(action=="finish.drain") args+mapOf("open_path" to syncOwner?.currentPath()) else args) { value,error ->
                if(action=="finish.ack" && error==null && value?.get("retained")!=true && a.positionOwner()==owner) queue.execute {
                    (args["token"] as? String)?.let { syncOwner(app).acknowledgeCapture(a,it) }
                }
                if(action=="finish.drain" && value?.get("status_pending")==true) retryStatus(app,owner,60000)
                main.post { done(value,error) }
            }
            fun publishPositions(tokens:List<String>,index:Int=0) {
                if(index>=tokens.size) { deliver();return }
                val token=tokens[index]
                a.statusPositioned(owner,token) { value,error -> queue.execute {
                    try {
                        if(error!=null) throw ServerFailure(error)
                        if(value?.get("missing")==true) syncOwner(app).acknowledgeCapture(a,token) else syncOwner(app).notifyCapture(a,token)
                        publishPositions(tokens,index+1)
                    } catch(e:ServerFailure) { fail(e.kind) }
                    catch(_:Exception) { fail("unavailable") }
                } }
            }
            fun drainAndDeliver(hasStatus:Boolean) {
                if(hasStatus && !Reading.now(app)) {
                    val drained=syncOwner(app).drain(a)
                    (drained["error"] as? String)?.let { throw ServerFailure(it) }
                }
                if(hasStatus) publishPositions(syncOwner(app).completedCaptures(a)) else deliver()
            }
            fun captureNext(remaining:Int,hadStatus:Boolean) {
                if(remaining==0) { drainAndDeliver(hadStatus);return }
                a.statusCapture(owner,syncOwner?.currentPath()) { capture,error -> queue.execute {
                    try {
                        if(error!=null) throw ServerFailure(error)
                        val hasStatus=hadStatus || capture?.get("has_status")==true
                        if(hasStatus && (a.owner()!=owner || a.positionOwner()!=owner)) throw ServerFailure("canceled")
                        val row=capture?.get("capture") as? Map<*,*>
                        if(row==null) drainAndDeliver(hasStatus) else {
                            val token=capture["token"] as? String ?: throw ServerFailure("invalid")
                            syncOwner(app).captureOnce(a,row,token)
                            a.statusCaptured(owner,token) { _,ackError -> queue.execute {
                                try {
                                    if(ackError!=null) throw ServerFailure(ackError)
                                    captureNext(remaining-1,true)
                                } catch(e:ServerFailure) { fail(e.kind) }
                                catch(_:Exception) { fail("unavailable") }
                            } }
                        }
                    } catch(e:ServerFailure) { fail(e.kind) }
                    catch(_:Exception) { fail("unavailable") }
                } }
            }
            try {
                // Account-scoped tokens link bounded catalog intents to the sole lifecycle writer.
                if(action=="finish.drain") captureNext(24,false) else deliver()
            } catch(e:ServerFailure) { fail(e.kind) }
            catch(_:Exception) { fail("unavailable") }
        }
    }
    fun catalogControl(ctx: Context, owner: String, action: String, manual: Boolean, done: (Map<String,Any?>?,String?) -> Unit) {
        val app=ctx.applicationContext
        queue.execute {
            try { adapter(app).catalogControl(owner,action,manual) { value,error -> main.post { done(value,error) } } }
            catch(e: ServerFailure) { main.post { done(null,e.kind) } }
            catch(_: Exception) { main.post { done(null,"unavailable") } }
        }
    }
    fun acquireCover(ctx: Context, key: String, done: (Map<String, Any?>?, String?) -> Unit) {
        val app = ctx.applicationContext
        queue.execute {
            val start = System.nanoTime()
            fun complete(result: Map<String, Any?>?, error: String?) {
                OLog.i("library.cover.acquire ms=${(System.nanoTime()-start)/1_000_000}")
                main.post { done(result,error) }
            }
            try { adapter(app).acquireCover(key,::complete) }
            catch (e: ServerFailure) { complete(null,e.kind) }
            catch (_: Exception) { complete(null,"unavailable") }
        }
    }
    fun acquireCoverReference(ctx: Context, reference: String, refresh: Boolean, owner: String, done: (Map<String, Any?>?, String?) -> Unit) {
        val app=ctx.applicationContext
        queue.execute {
            try { adapter(app).acquireCoverReference(reference,refresh,owner) { result,error -> main.post { done(result,error) } } }
            catch (e: ServerFailure) { main.post { done(null,e.kind) } }
            catch (_: Exception) { main.post { done(null,"unavailable") } }
        }
    }
    fun download(ctx: Context, key: String, destination: File, done: (String?) -> Unit) = command(ctx, {
        require(Places.inside(destination.path,Places.roots()+DeviceStorage.downloadRoot(Worker.root())) != null)
        if (!it.download(key,destination)) throw ServerFailure("unavailable")
    }, done)
    @Synchronized fun refresh(ctx: Context) {
        val now = System.currentTimeMillis()
        if (now < nextRefreshAt) return
        nextRefreshAt = now + 300000
        command(ctx, { it.refreshStats() }, {})
    }
}
