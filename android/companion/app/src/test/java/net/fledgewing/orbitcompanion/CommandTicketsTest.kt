// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test

class CommandTicketsTest {
    @Test fun abandonedCoverTicketsCanSaturateAdmissionWithoutAnyElapsedTimeout() {
        val jobs=CommandTickets()
        repeat(32){jobs.admit("cover-$it",1000,"covers.acquire")}
        // Navigation abandoned these callbacks. Even already-ready image results
        // occupy admission slots until delivered or explicitly retired.
        repeat(32){jobs.complete("cover-$it",mapOf("local_path" to "synthetic/cover-$it.jpg"))}
        assertThrows(IllegalArgumentException::class.java){jobs.admit("full-refresh",1001,"catalog.control")}
        assertEquals(4,jobs.retireCoverResults((0..3).map{"cover-$it"}))
        jobs.admit("full-refresh",1001,"catalog.control")
        assertNotNull(jobs["full-refresh"])
        assertEquals(29,jobs.size)
        // Completion of the independent durable cover task never recreates the
        // delivery slot after its initiating screen has gone away.
        jobs.complete("cover-0",mapOf("local_path" to "synthetic/late.jpg"))
        assertNull(jobs["cover-0"]);assertEquals(29,jobs.size)
    }
    @Test fun coverRetirementCannotCancelOtherCommandsOrChangeTheirCurrentness() {
        val jobs=CommandTickets()
        for((id,op) in listOf("cover" to "covers.acquire","sign-in" to "account.signIn","login" to "login.save","catalog" to "catalog.control"))jobs.admit(id,0,op)
        assertEquals(1,jobs.retireCoverResults(listOf("cover","sign-in","login","catalog")))
        assertEquals(setOf("sign-in","login","catalog"),jobs.keys)
        assertFalse(CommandDeadline.expired(jobs["sign-in"]!!.op,0,44999))
        assertTrue(CommandDeadline.expired(jobs["sign-in"]!!.op,0,45000))
        jobs.complete("catalog",mapOf("ok" to true))
        assertEquals(mapOf("ok" to true),jobs["catalog"]!!.body)
        assertEquals(0,jobs.retireCoverResults(listOf("missing","sign-in")))
    }
    @Test fun retirementValidatesTheWholeFourTicketWindowBeforeMutating() {
        val jobs=CommandTickets()
        repeat(8){jobs.admit("cover-$it",0,"covers.acquire")}
        assertThrows(IllegalArgumentException::class.java){jobs.retireCoverResults((0..4).map{"cover-$it"})}
        assertThrows(IllegalArgumentException::class.java){jobs.retireCoverResults(listOf("cover-0","x".repeat(65)))}
        assertThrows(IllegalArgumentException::class.java){jobs.retireCoverResults(listOf("cover-0",""))}
        assertEquals(8,jobs.size)
        assertEquals(1,jobs.retireCoverResults(listOf("cover-0","cover-0")))
        assertEquals(7,jobs.size)
        jobs.admit("after-cleanup",120001,"catalog.control")
        assertEquals(setOf("after-cleanup"),jobs.keys)
    }
}
