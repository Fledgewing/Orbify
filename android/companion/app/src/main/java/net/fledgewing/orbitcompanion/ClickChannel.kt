package net.fledgewing.orbitcompanion

import java.net.Socket
import java.net.ServerSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/**
 * One interception path (v0.4.2, android/docs/BTKEYS-DESIGN.md "One path"): with the accessibility
 * service on, it takes mapped keys in every app. In KOReader it doesn't tap: it sends the
 * action to the patch, which does it exactly. Pure, tested.
 */
object ClickRoute {
    enum class Route { PASS, TO_PATCH, ACT }

    /**
     * [fg]: the app in front; [own]: the companion (the capture screen needs raw keys);
     * [patchListening]: the patch holds the /clicks channel. Without it KOReader gets the key
     * and the patch's own key path (the fallback) handles it.
     */
    fun route(fg: String?, own: String, patchListening: Boolean): Route = when (fg) {
        own -> Route.PASS
        Koreader.PKG -> if (patchListening) Route.TO_PATCH else Route.PASS
        else -> Route.ACT
    }

    /** Channel lines (android/docs/INTERFACE.md "/clicks"). */
    fun clickLine(action: ClickAction, seq: Int): String = "CLICK ${action.inKoreader.key} $seq\n"
    fun serviceLine(on: Boolean): String = "SERVICE ${if (on) "on" else "off"}\n"
    fun settingsLine(at: Long): String = "SETTINGS $at\n"
    fun proofLine(proof: String): String = "ORBIT $proof\n"
}

/**
 * The click channel's keys (docs/design/security.md): the plugin gets a key and a proof through
 * the caller-checked call, sends the key with `GET /clicks`, and trusts the channel only once its
 * first line carries the proof. Another app can neither open the channel nor pose as it.
 */
class ClickKeys(private val random: java.security.SecureRandom = java.security.SecureRandom(), private val keepMs: Long = 60_000L) {
    private val issued = HashMap<String, Pair<String, Long>>()

    private fun hex(): String = ByteArray(16).also { random.nextBytes(it) }.joinToString("") { "%02x".format(it) }

    @Synchronized
    fun issue(nowMs: Long): Pair<String, String> {
        issued.entries.removeAll { nowMs - it.value.second > keepMs }
        val key = hex()
        val proof = hex()
        issued[key] = proof to nowMs
        return key to proof
    }

    @Synchronized
    fun take(key: String?, nowMs: Long): String? {
        val e = issued.remove(key ?: return null) ?: return null
        return if (nowMs - e.second <= keepMs) e.first else null
    }
}

/**
 * The patch's end of `GET /clicks` on the loopback status port: a kept-open connection that
 * gets one line per action. The patch watches the socket in KOReader's own event loop, so
 * nothing polls. A reader thread notices the patch going away at once.
 */
object ClickChannel {
    private val clients = CopyOnWriteArrayList<Socket>()
    private val keys = ClickKeys()
    /** Runtime dependency; tests supply an ephemeral-port listener. */
    @Volatile internal var listener: ClickListener? = null

    /** Required library transport, independent of optional foreground helpers.
     * Bind before the trusted provider hands out a key so an immediate connect
     * cannot race the accept thread. No service or notification is started. */
    @Synchronized fun ensureBound(ctx: android.content.Context) {
        val app=ctx.applicationContext
        val runtime=listener ?: ClickListener(Contract.STATUS_PORT,::accept,{socket,version,proof ->
            Prefs(app).apply {
                patchSeenAt=System.currentTimeMillis()
                patchSeenVia="clicks"
            }
            add(socket,version,proof)
        }).also {listener=it}
        runtime.ensureBound()
    }

    /** A key and its proof for the plugin's next `GET /clicks` (asked through CommandProvider). */
    fun newKey(): Pair<String, String> = keys.issue(android.os.SystemClock.elapsedRealtime())

    /** The proof for [key] when the plugin asked for it (once, within a minute), else null. */
    fun accept(key: String?): String? = keys.take(key, android.os.SystemClock.elapsedRealtime())
    private val io = Executors.newSingleThreadExecutor { r -> Thread(r, "orbit-clicks").apply { isDaemon = true } }
    @Volatile
    private var seq = 0

    val listening: Boolean get() = clients.isNotEmpty()

    /**
     * Called on the status server's thread for `GET /clicks` (headers already read), with the
     * proof for the key it carried: the first line proves to the plugin that this is the companion.
     */
    fun add(s: Socket, patchVersion: String?, proof: String) {
        try {
            s.tcpNoDelay = true
            s.soTimeout = 0
            val out = s.getOutputStream()
            out.write(("HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: keep-alive\r\n\r\n" +
                ClickRoute.proofLine(proof) + ClickRoute.serviceLine(ClickerService.connected)).toByteArray(Charsets.ISO_8859_1))
            out.flush()
        } catch (e: Exception) {
            OLog.w("clicks: patch channel failed to start", e)
            runCatching { s.close() }
            return
        }
        clients += s
        io.execute { EventMailbox.replay(java.io.File(SleepScreen.dir().parentFile, "orbit-cache")) }
        OLog.i("clicks: patch ${patchVersion ?: "?"} listening (service ${if (ClickerService.connected) "on" else "off"})")
        thread(name = "orbit-clicks-peer", isDaemon = true) {
            try {
                while (s.getInputStream().read() >= 0) Unit
            } catch (_: Exception) {
            }
            drop(s, "closed by KOReader")
        }
    }

    private fun drop(s: Socket, why: String) {
        if (clients.remove(s)) OLog.i("clicks: patch channel $why")
        runCatching { s.close() }
    }

    /** Send an action to the patch; false when no patch is listening. */
    fun send(a: ClickAction): Boolean {
        if (clients.isEmpty()) return false
        val line = ClickRoute.clickLine(a, ++seq)
        write(line)
        return true
    }

    /** A bounded durable batch; persistence precedes delivery, acknowledgement follows dispatch. */
    fun eventBatch(bytes: ByteArray) {
        if (clients.isEmpty() || bytes.size > EventMailbox.MAX_BATCH_BYTES) return
        val hex = CharArray(bytes.size * 2)
        val digits = "0123456789abcdef"
        bytes.forEachIndexed { i, b ->
            val n = b.toInt() and 255
            hex[i * 2] = digits[n ushr 4]; hex[i * 2 + 1] = digits[n and 15]
        }
        write("EVENTS " + String(hex) + "\n")
    }

    /** A setting changed here: the plugin reads /status now (docs/design/companion-settings.md §4.5). */
    fun settings(at: Long) {
        if (clients.isNotEmpty()) write(ClickRoute.settingsLine(at))
    }

    /** The service came or went: the patch turns its own key path off or on. */
    fun service(on: Boolean) {
        if (clients.isNotEmpty()) write(ClickRoute.serviceLine(on))
    }

    /** Worker-published bounded views. KOReader never opens shared storage to paint. */
    fun library(owner: String, request: String, body: ByteArray) {
        if (clients.isEmpty()) return
        val ownerBytes = owner.toByteArray(Charsets.UTF_8)
        val requestBytes = request.toByteArray(Charsets.ISO_8859_1)
        require(ownerBytes.size in 1..256 && requestBytes.size in 1..8192 && body.size <= 16384)
        // Hex makes embedded Lua newlines unambiguous without parsing on the socket thread.
        fun hex(bytes: ByteArray): String {
            val digits = "0123456789abcdef"
            return buildString(bytes.size * 2) { for (b in bytes) {
                val n = b.toInt() and 255
                append(digits[n ushr 4]); append(digits[n and 15])
            } }
        }
        write("LIBRARY ${hex(ownerBytes)} ${hex(requestBytes)} ${hex(body)}\n")
    }

    private fun write(line: String) {
        io.execute {
            clients.forEach { s ->
                try {
                    s.getOutputStream().apply { write(line.toByteArray(Charsets.ISO_8859_1)); flush() }
                } catch (e: Exception) {
                    drop(s, "write failed ($e)")
                }
            }
        }
    }
}

/** Small loopback-only listener. Construction does no work; ensureBound binds
 * synchronously and all accept/header work runs on bounded daemon workers.
 * Owned by the process's ClickChannel, never an optional Android service. */
internal class ClickListener(private val port: Int,
    private val authorize: (String?) -> String?,
    private val accepted: (Socket,String?,String) -> Unit,
) : AutoCloseable {
    private var server: ServerSocket? = null
    private val pending=java.util.concurrent.ConcurrentHashMap.newKeySet<Socket>()
    private val workers=java.util.concurrent.ThreadPoolExecutor(0,4,10,java.util.concurrent.TimeUnit.SECONDS,
        java.util.concurrent.ArrayBlockingQueue(8),java.util.concurrent.ThreadFactory { task ->
            Thread(task,"orbit-channel-header").apply {isDaemon=true}
        })

    @Synchronized fun ensureBound(): Int {
        server?.takeUnless {it.isClosed}?.let {return it.localPort}
        val socket=ServerSocket()
        try {
            socket.reuseAddress=true
            socket.bind(InetSocketAddress(InetAddress.getByAddress(byteArrayOf(127,0,0,1)),port),8)
        } catch(error:Exception) {socket.close();throw error}
        server=socket
        thread(name="orbit-channel-accept",isDaemon=true) {
            try {
                while(!socket.isClosed) {
                    val peer=socket.accept()
                    pending.add(peer)
                    try {workers.execute {serve(peer)}} catch(_:java.util.concurrent.RejectedExecutionException) {
                        pending.remove(peer);runCatching {peer.close()}
                    }
                }
            } catch(_:Exception) {
                // Process shutdown or a failed listener. A subsequent trusted
                // key request can bind again; no periodic restart loop.
            } finally {
                runCatching {socket.close()}
                synchronized(this) {if(server===socket)server=null}
            }
        }
        return socket.localPort
    }

    private fun serve(peer: Socket) {
        var handedOff=false
        try {
            peer.soTimeout=2000
            val deadline=System.nanoTime()+2_000_000_000L
            val input=peer.getInputStream()
            var remaining=8192
            fun line(): String {
                val bytes=java.io.ByteArrayOutputStream()
                while(true) {
                    val left=deadline-System.nanoTime()
                    require(left>0)
                    val timeout=((left+999999)/1000000).toInt().coerceAtLeast(1)
                    if(peer.soTimeout!=timeout)peer.soTimeout=timeout
                    val value=input.read()
                    require(value>=0 && --remaining>=0 && bytes.size()<1024)
                    if(value==10)break
                    if(value!=13)bytes.write(value)
                }
                return bytes.toString(Charsets.ISO_8859_1.name())
            }
            val request=line().split(' ')
            var headers=0
            while(line().isNotEmpty())require(++headers<=64)
            val path=request.getOrNull(1)
            val proof=if(request.size==3 && request[0]=="GET" && path?.substringBefore('?')=="/clicks")
                authorize(Regex("[?&]key=([0-9a-f]+)").find(path)?.groupValues?.get(1)) else null
            if(proof!=null) {
                val version=Regex("[?&]patch_version=([0-9A-Za-z.+-]+)").find(path!!)?.groupValues?.get(1)
                accepted(peer,version,proof)
                handedOff=true
            } else {
                val body="{\"error\":\"not found\"}"
                peer.getOutputStream().apply {
                    write(("HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\nContent-Length: ${body.length}\r\nConnection: close\r\n\r\n"+body).toByteArray(Charsets.ISO_8859_1))
                    flush()
                }
            }
        } catch(_:Exception) {
            // Incomplete/oversized headers, expired keys and peer departure are
            // transport failures; never print the credential-bearing request.
        } finally {
            pending.remove(peer)
            if(!handedOff)runCatching {peer.close()}
        }
    }

    @Synchronized override fun close() {
        server?.let {runCatching {it.close()}}
        server=null
        pending.forEach {runCatching {it.close()}}
        pending.clear()
    }
}
