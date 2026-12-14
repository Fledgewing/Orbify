// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion
import org.junit.Assert.*
import org.junit.Test
class CommandDeadlineTest {
    @Test fun accountQueueWaitAndTransportShareOneBoundedLifetime() {
        for(op in listOf("account.signIn","login.save")) {
            assertFalse(CommandDeadline.expired(op,1000,45999))
            assertTrue(CommandDeadline.expired(op,1000,46000))
            assertTrue(CommandDeadline.expired(op,1000,180000))
        }
        assertFalse(CommandDeadline.expired("sync.capture",1000,46000))
        assertTrue(CommandDeadline.expired("sync.capture",1000,121000))
    }
}
