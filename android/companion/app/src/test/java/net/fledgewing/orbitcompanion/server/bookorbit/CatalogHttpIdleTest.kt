package net.fledgewing.orbitcompanion.server.bookorbit

import java.net.ServerSocket
import java.nio.charset.StandardCharsets
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Test

/** Local transport evidence: a pooled socket silently closed between requests is reopened. */
class CatalogHttpIdleTest {
    @Test fun remoteIdleCloseDoesNotPoisonTheNextCatalogRequest() {
        ServerSocket(0).use { server ->
            server.soTimeout=5000
            val executor=Executors.newSingleThreadExecutor()
            val task=executor.submit {
                repeat(2) {
                    server.accept().use { socket ->
                        socket.soTimeout=5000
                        val input=socket.getInputStream().bufferedReader(StandardCharsets.US_ASCII)
                        while(!input.readLine().isNullOrEmpty()) { /* consume headers without recording them */ }
                        socket.getOutputStream().apply {
                            write("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\n{}".toByteArray(StandardCharsets.US_ASCII));flush()
                        }
                        // Advertised keep-alive, then the peer silently expires the pooled connection.
                    }
                }
            }
            try {
                repeat(2) {
                    val reply=AdapterWorker.UrlHttp.get("http://localhost:${server.localPort}/",emptyMap(),null,1024)
                    assertEquals(200,reply.code)
                    assertEquals("{}",reply.body!!.toString(StandardCharsets.US_ASCII))
                }
                task.get(8,TimeUnit.SECONDS)
            } finally { executor.shutdownNow() }
        }
    }
}
