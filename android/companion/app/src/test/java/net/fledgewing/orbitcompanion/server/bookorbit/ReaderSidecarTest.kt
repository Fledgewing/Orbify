// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.LuaValue
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class ReaderSidecarTest {
    @get:Rule val tmp = TemporaryFolder()

    // The layout KOReader's dump.lua writes: arrays as explicit `[1] =` keys.
    private val native = """-- we can read Lua syntax here!
return {
    ["annotations"] = {
        [1] = {
            ["datetime"] = "2026-12-09 19:25:03",
            ["pos0"] = "/body/DocFragment[3]/body/p[2]/text().0",
            ["text"] = "first",
        },
        [2] = {
            ["datetime"] = "2026-12-09 19:26:00",
            ["pos0"] = "/body/DocFragment[4]/body/p[1]/text().0",
            ["text"] = "second",
        },
    },
    ["cre_dom_version"] = {
        [1] = 20240114,
    },
    ["copt_word_spacing"] = {
        [1] = 95,
        [2] = 75,
    },
    ["stats"] = {
        ["performance_in_pages"] = {
            [1796844302] = 5,
        },
    },
    ["summary"] = {
        ["status"] = "reading",
    },
    ["bookmarks"] = {},
}
"""

    @Test fun aSidecarWrittenBackKeepsKOReadersArraysAndNumberKeys() {
        val settings = File(tmp.root, "koreader/settings").apply { mkdirs() }
        val book = File(tmp.root, "Books/b.epub").apply { parentFile!!.mkdirs(); writeText("x") }
        val sidecar = File(tmp.root, "Books/b.sdr/metadata.epub.lua").apply { parentFile!!.mkdirs(); writeText(native, Charsets.ISO_8859_1) }
        val sidecars = ReaderSidecar(File(settings, "settings.reader.lua"), { null }, { true })

        val data = sidecars.read(book)
        assertEquals(listOf("first", "second"), (data["annotations"] as List<*>).map { (it as Map<*, *>)["text"] })
        sidecars.write(book, data + ("summary" to mapOf("status" to "complete")))

        val written = String(sidecar.readBytes(), Charsets.ISO_8859_1)
        assertTrue(written, written.contains("[\"cre_dom_version\"]={20240114}"))
        assertTrue(written, written.contains("[\"copt_word_spacing\"]={95,75}"))
        assertTrue(written, written.contains("[\"performance_in_pages\"]={[1796844302]=5}"))
        assertTrue(written, !written.contains("[\"1\"]"))
        val again = sidecars.read(book)
        assertEquals(data - "summary", again - "summary")
        assertEquals(mapOf("status" to "complete"), (again["summary"] as Map<*, *>).entries.associate { it.key.toString() to it.value })
    }

    @Test fun anEmptySidecarReadsAsNoData() {
        val book = File(tmp.root, "Books/e.epub").apply { parentFile!!.mkdirs(); writeText("x") }
        File(tmp.root, "Books/e.sdr/metadata.epub.lua").apply { parentFile!!.mkdirs(); writeText("return {}") }
        assertEquals(emptyMap<String, Any?>(), ReaderSidecar(File(tmp.root, "settings.reader.lua"), { null }, { true }).read(book))
        assertEquals(listOf(1L, 2L), LuaValue.parseNative("{[1]=1,[2]=2}".toByteArray()))
    }
}
