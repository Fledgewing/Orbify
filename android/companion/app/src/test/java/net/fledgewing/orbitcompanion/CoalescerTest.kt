package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test

class CoalescerTest {
    @Test fun waitingRequestsJoinOneRunWithTheNewestValueAndLaterOnesStartAnother() {
        val c = Coalescer<String, Int>()
        val got = ArrayList<String>()
        assertTrue(c.offer("epoch-1") { got.add("a$it") })
        assertFalse(c.offer("epoch-2") { got.add("b$it") })
        assertFalse(c.offer("epoch-3") { got.add("c$it") })
        val (value, waiters) = c.take()
        assertEquals("epoch-3", value)
        assertTrue(c.offer("epoch-4") { got.add("d$it") })
        waiters.forEach { it(1) }
        assertEquals(listOf("a1", "b1", "c1"), got)
        val (next, rest) = c.take()
        assertEquals("epoch-4", next); assertEquals(1, rest.size)
    }
}
