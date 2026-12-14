package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowLog

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class LogPrivacyTest {
    @Test fun warningNeverPublishesThrowableMessagesOrCauses() {
        ShadowLog.clear()
        val sensitive = "private-fixture-value"
        OLog.w("worker: request failed", IllegalStateException(sensitive, RuntimeException(sensitive)))
        val entry = ShadowLog.getLogsForTag(OLog.TAG).single()
        assertFalse(entry.msg.contains(sensitive))
        assertNull("Android must not render the raw throwable or its causes", entry.throwable)
        assertTrue(entry.msg.contains("IllegalStateException"))
    }
}
