package net.fledgewing.orbitcompanion.server.bookorbit

import org.junit.Assert.*
import org.junit.Test

class CatalogLogPrivacyTest {
    @Test fun diagnosticsNeverContainQueryValuesOrRouteIdentities() {
        val marker = "private-fixture-value"
        for (path in listOf("/koreader/plugin/catalog/books?deviceId=$marker&author=$marker", "/koreader/plugin/catalog/sections/$marker", "/$marker")) {
            assertFalse(MirrorLogic.diagnosticPath(path).contains(marker))
        }
    }
}
