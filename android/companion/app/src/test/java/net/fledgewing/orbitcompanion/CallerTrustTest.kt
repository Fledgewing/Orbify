package net.fledgewing.orbitcompanion

import android.app.Application
import android.os.Bundle
import android.os.Looper
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowBinder
import java.io.File

/** The caller check (docs/design/security.md): only the pinned KOReader reaches the companion. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class CallerTrustTest {
    private lateinit var app: Application
    private val signers = HashMap<String, Set<String>>()
    private val defaultSigners = KoreaderTrust.signersOf
    private val ko = Koreader.PKG
    private val koUid = 10_123
    private val otherUid = 10_456
    private var priorListener: ClickListener? = null
    private lateinit var listener: ClickListener

    @Before
    fun setUp() {
        app = RuntimeEnvironment.getApplication()
        app.getSharedPreferences("caller_trust", 0).edit().clear().commit()
        KoreaderTrust.signersOf = { _, pkg -> signers[pkg] ?: emptySet() }
        shadowOf(app.packageManager).setPackagesForUid(koUid, ko)
        shadowOf(app.packageManager).setPackagesForUid(otherUid, "com.example.other")
        signers[ko] = setOf("AA:01")
        signers["com.example.other"] = setOf("BB:02")
        priorListener=ClickChannel.listener
        listener=ClickListener(0,ClickChannel::accept) {socket,_,proof ->
            socket.getOutputStream().write(("HTTP/1.1 200 OK\r\n\r\n"+ClickRoute.proofLine(proof)).toByteArray())
            socket.close()
        }
        ClickChannel.listener=listener
    }

    @After
    fun tearDown() {
        KoreaderTrust.signersOf = defaultSigners
        ShadowBinder.reset()
        listener.close()
        ClickChannel.listener=priorListener
    }

    private fun call(uid: Int, method: String, extras: Bundle? = null): Bundle? {
        ShadowBinder.setCallingUid(uid)
        val p = Robolectric.setupContentProvider(CommandProvider::class.java, CommandProvider.AUTHORITY)
        return p.call(method, null, extras).also { shadowOf(Looper.getMainLooper()).idle() }
    }

    @Test fun theRuleIsPinOnFirstUseThenAcceptOnlyThatCopy() {
        val sig = mapOf(ko to setOf("AA"), KoreaderRelease.FDROID_PKG to setOf("FD"), "x" to setOf("CC"))
        val first = CallerTrust.decide(null, listOf(ko), sig::getValue)
        assertEquals(CallerTrust.Verdict.PIN, first.verdict)
        val pin = first.pin!!
        assertEquals(CallerTrust.Verdict.ACCEPT, CallerTrust.decide(pin, listOf(ko)) { setOf("AA", "RR") }.verdict) // a rotation keeps the old one
        assertEquals(CallerTrust.Verdict.CHANGED, CallerTrust.decide(pin, listOf(ko)) { setOf("ZZ") }.verdict)
        assertEquals("the other KOReader package", CallerTrust.Verdict.CHANGED, CallerTrust.decide(pin, listOf(KoreaderRelease.FDROID_PKG), sig::getValue).verdict)
        assertEquals(CallerTrust.Verdict.REFUSE, CallerTrust.decide(pin, listOf("x"), sig::getValue).verdict)
        assertEquals(CallerTrust.Verdict.REFUSE, CallerTrust.decide(null, listOf("x"), sig::getValue).verdict)
        assertEquals("unreadable certificate", CallerTrust.Verdict.REFUSE, CallerTrust.decide(null, listOf(ko)) { emptySet() }.verdict)
        assertEquals(pin, CallerTrust.Pin.decode(pin.encode()))
        assertNull(CallerTrust.Pin.decode("")); assertNull(CallerTrust.Pin.decode("pkg|"))
    }

    @Test fun koreaderIsPinnedAndAcceptedAnotherAppIsRefused() {
        assertEquals("1", call(koUid, Contract.SETUP_LATER)?.getString("ok"))
        assertEquals(CallerTrust.Pin(ko, setOf("AA:01")), KoreaderTrust.pin(app))
        val r = call(otherUid, Worker.ACTION_STORAGE, Bundle().apply { putString("cover_dir", "/sdcard/DCIM") })
        assertEquals("0", r?.getString("ok"))
        assertEquals("caller", r?.getString("why"))
        assertEquals("the pin stays", CallerTrust.Pin(ko, setOf("AA:01")), KoreaderTrust.pin(app))
        assertEquals("an unknown method", "0", call(koUid, "${Contract.PACKAGE}.action.DELETE_EVERYTHING")?.getString("ok"))
    }

    @Test fun nothingIsAcceptedBeforeKoreaderFromAnotherApp() {
        assertEquals("0", call(otherUid, Contract.SETUP_LATER)?.getString("ok"))
        assertNull("another app is never pinned", KoreaderTrust.pin(app))
    }

    @Test fun aReplacedKoreaderIsRefusedUntilTheUserTrustsIt() {
        call(koUid, Contract.SETUP_LATER)
        signers[ko] = setOf("EE:99") // KOReader reinstalled from another source
        assertEquals("0", call(koUid, Contract.SETUP_LATER)?.getString("ok"))
        val changed = KoreaderTrust.changed(app)
        assertNotNull("Setup shows KOReader changed", changed)
        assertFalse("its command is dropped", KoreaderTrust.koreaderTrusted(app))
        // The Setup row: label, the question, its Trust button; then trusted.
        val row = Setup.checks(app).single { it.id == KoreaderTrust.ROW_ID }
        assertTrue(row.detail.startsWith("KOReader changed: trust this copy?"))
        assertEquals("Trust", row.action)
        KoreaderTrust.trustChanged(app)
        assertEquals(CallerTrust.Pin(ko, setOf("EE:99")), KoreaderTrust.pin(app))
        assertNull(KoreaderTrust.changed(app))
        assertEquals("1", call(koUid, Contract.SETUP_LATER)?.getString("ok"))
        assertTrue(Setup.checks(app).none { it.id == KoreaderTrust.ROW_ID })
    }

    @Test fun theOldCopyBackClearsTheQuestion() {
        call(koUid, Contract.SETUP_LATER)
        signers[ko] = setOf("EE:99")
        call(koUid, Contract.SETUP_LATER)
        signers[ko] = setOf("AA:01")
        assertNull(KoreaderTrust.changed(app))
        assertEquals("1", call(koUid, Contract.SETUP_LATER)?.getString("ok"))
    }

    @Test fun aCommandOnKoreadersStartIsConfirmedOnceAndOnlyWhenSent() {
        val sent = SentCommands(keepMs = 1000)
        sent.record("restart", 100)
        assertFalse("never sent", sent.take("full_refresh", 200))
        assertTrue(sent.take("restart", 200))
        assertFalse("used up", sent.take("restart", 300))
        sent.record("home", 100)
        assertFalse("too old", sent.take("home", 1200))
        assertFalse(sent.take(null, 200))
        // Through the provider: only the pinned KOReader may ask.
        SentCommands.shared.record("signin", android.os.SystemClock.elapsedRealtime())
        val ask = Bundle().apply { putString("command", "signin") }
        assertEquals("another app can't take it", "0", call(otherUid, CommandProvider.TAKE_COMMAND, ask)?.getString("ok"))
        assertEquals("1", call(koUid, CommandProvider.TAKE_COMMAND, ask)?.getString("ok"))
        assertEquals("0", call(koUid, CommandProvider.TAKE_COMMAND, ask)?.getString("ok"))
    }

    @Test fun theClickChannelOpensOnlyWithAKeyFromTheCall() {
        val keys = ClickKeys(keepMs = 1000)
        val (key, proof) = keys.issue(0)
        assertNull(keys.take("guess", 10))
        assertEquals(proof, keys.take(key, 10))
        assertNull("once", keys.take(key, 20))
        val (late, _) = keys.issue(0)
        assertNull("too late", keys.take(late, 2000))
        assertNull(keys.take(null, 0))
        assertEquals("0", call(otherUid, CommandProvider.CLICKS)?.getString("ok"))
        val r = call(koUid, CommandProvider.CLICKS)!!
        assertEquals(r.getString("proof"), ClickChannel.accept(r.getString("key")))
        assertNull(ClickChannel.accept(r.getString("key")))
    }

    @Test fun trustedLibraryChannelIsReadyWithoutAnOptionalForegroundService() {
        assertNull(OrbitService.current)
        val reply=call(koUid,CommandProvider.CLICKS)!!
        assertEquals("1",reply.getString("ok"))
        val port=listener.ensureBound()
        java.net.Socket(java.net.InetAddress.getLoopbackAddress(),port).use { socket ->
            socket.soTimeout=2000
            socket.getOutputStream().write(("GET /clicks?key=${reply.getString("key")} HTTP/1.1\r\n\r\n").toByteArray())
            val received=socket.getInputStream().bufferedReader().readText()
            assertTrue(received.contains(ClickRoute.proofLine(reply.getString("proof")!!)))
        }
        assertNull("channel availability does not start the optional service",OrbitService.current)
    }

    @Test fun optionalServiceStopAndRestartLeaveTheCoreListenerAvailable() {
        Prefs(app).apply {mode=OrbitMode.ADDON;helperWifi=false;helperPin=false;helperSleepSync=false}
        val port=listener.ensureBound()
        repeat(2) {
            val service=Robolectric.buildService(OrbitService::class.java).create()
            assertEquals(port,listener.ensureBound())
            service.destroy()
            assertNull(OrbitService.current)
            val reply=call(koUid,CommandProvider.CLICKS)!!
            java.net.Socket(java.net.InetAddress.getLoopbackAddress(),port).use { socket ->
                socket.soTimeout=2000
                socket.getOutputStream().write(("GET /clicks?key=${reply.getString("key")} HTTP/1.1\r\n\r\n").toByteArray())
                assertTrue(socket.getInputStream().bufferedReader().readText().contains(ClickRoute.proofLine(reply.getString("proof")!!)))
            }
        }
    }

    @Test fun onlyTheShellMayAskForKoreadersRestart() {
        assertEquals("0", call(koUid, CommandProvider.RESTART_KOREADER)?.getString("ok"))
        assertEquals("0", call(otherUid, CommandProvider.RESTART_KOREADER)?.getString("ok"))
        assertEquals("1", call(android.os.Process.SHELL_UID, CommandProvider.RESTART_KOREADER)?.getString("ok"))
        assertEquals("the shell gets nothing else", "0", call(android.os.Process.SHELL_UID, Contract.SETUP_LATER)?.getString("ok"))
    }

    /** Every command KOReader sends is one the provider accepts, and the receiver no longer takes any. */
    @Test fun theReceiverIsNotExportedAndTakesNoCommands() {
        val manifest = listOf(File("src/main/AndroidManifest.xml"), File("app/src/main/AndroidManifest.xml")).first { it.isFile }.readText()
        val receiver = manifest.substringAfter("android:name=\".CommandReceiver\"").substringBefore("</receiver>")
        assertTrue(receiver.contains("android:exported=\"false\""))
        CommandProvider.COMMANDS.forEach { assertFalse("$it not on the receiver", receiver.contains(it)) }
        val provider = manifest.substringAfter("android:name=\".CommandProvider\"").substringBefore("/>")
        assertTrue(provider.contains("android:authorities=\"${CommandProvider.AUTHORITY}\""))
    }
}
