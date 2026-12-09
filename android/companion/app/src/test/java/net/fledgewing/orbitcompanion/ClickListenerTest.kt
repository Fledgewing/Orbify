// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test
import java.net.InetAddress
import java.net.Socket

class ClickListenerTest {
    private fun request(port: Int, text: String): String = Socket(InetAddress.getByAddress(byteArrayOf(127,0,0,1)),port).use { socket ->
        socket.soTimeout=3000
        socket.getOutputStream().write(text.toByteArray(Charsets.ISO_8859_1))
        socket.getOutputStream().flush()
        socket.getInputStream().bufferedReader(Charsets.ISO_8859_1).readText()
    }
    private fun listener(keys: ClickKeys, count: ()->Unit = {})=ClickListener(0,{key ->count();keys.take(key,1)}) {socket,_,proof ->
        socket.use {it.getOutputStream().write(("HTTP/1.1 200 OK\r\n\r\n"+ClickRoute.proofLine(proof)).toByteArray())}
    }
    @Test fun bindingIsSynchronousIdempotentAndIdleNeedsNoWork() {
        val keys=ClickKeys();val checks=java.util.concurrent.atomic.AtomicInteger()
        listener(keys){checks.incrementAndGet()}.use { runtime ->
            val port=runtime.ensureBound()
            assertTrue(port>0);assertEquals(port,runtime.ensureBound());assertEquals(0,checks.get())
            val (key,proof)=keys.issue(0)
            // Connect immediately after binding; no wait/retry for an accept thread.
            val reply=request(port,"GET /clicks?key=$key HTTP/1.1\r\n\r\n")
            assertTrue(reply.startsWith("HTTP/1.1 200"));assertTrue(reply.contains(ClickRoute.proofLine(proof)))
            assertEquals(1,checks.get())
            assertTrue(request(port,"GET /clicks?key=$key HTTP/1.1\r\n\r\n").startsWith("HTTP/1.1 404"))
        }
    }
    @Test fun onlyAuthenticatedGetClicksCanConsumeAKey() {
        val keys=ClickKeys()
        listener(keys).use { runtime ->
            val port=runtime.ensureBound();val(key,proof)=keys.issue(0)
            assertTrue(request(port,"POST /clicks?key=$key HTTP/1.1\r\n\r\n").startsWith("HTTP/1.1 404"))
            assertTrue(request(port,"GET /status?key=$key HTTP/1.1\r\n\r\n").startsWith("HTTP/1.1 404"))
            assertTrue(request(port,"GET /clicks?key=0000 HTTP/1.1\r\n\r\n").startsWith("HTTP/1.1 404"))
            assertTrue(request(port,"GET /clicks?key=$key HTTP/1.1\r\n\r\n").contains(ClickRoute.proofLine(proof)))
        }
    }
    @Test fun oversizedHeadersAreClosedBeforeAuthenticationAndRuntimeCanRestart() {
        val keys=ClickKeys();val checks=java.util.concurrent.atomic.AtomicInteger()
        listener(keys){checks.incrementAndGet()}.use { runtime ->
            val port=runtime.ensureBound();val(key,_)=keys.issue(0)
            val oversized="GET /clicks?key=$key HTTP/1.1\r\nX: "+"x".repeat(1100)+"\r\n\r\n"
            val reply=runCatching {request(port,oversized)}.getOrDefault("")
            assertFalse(reply.startsWith("HTTP/1.1 200"));assertEquals(0,checks.get())
            runtime.close()
            val restarted=runtime.ensureBound()
            assertTrue(request(restarted,"GET /clicks?key=$key HTTP/1.1\r\n\r\n").startsWith("HTTP/1.1 200"))
            assertEquals(1,checks.get())
        }
    }
}
