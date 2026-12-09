package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.LuaValue
import org.junit.Assert.*
import org.junit.Test

class CatalogPageDecoderTest {
    private val body = """{"items":[{"id":1,"title":"À title","authors":["名 Author"],"seriesId":3,"seriesIndex":"2.5","progressPercentage":0.4,"readStatus":null,"tags":[{"name":"ignored","deep":[1,null,true]}]}],"total":1,"buckets":[{"key":"À","index":0,"count":1}]}"""
    @Test fun onlyGlobalServerOrdersUseProjectedColumnsAndKeepBuckets() {
        val full = LuaValue.fromJson(body) as Map<*, *>
        for (sort in listOf("title", "author", "published", "recently_read", "series")) {
            val projected = CatalogPageDecoder.decode("/koreader/plugin/catalog/books?sort=$sort&order=asc&page=1&size=100&buckets=1", body)!!
            assertEquals(full.filterKeys { it != "items" }, projected.filterKeys { it != "items" })
            assertEquals((full["items"] as List<*>).map { (it as Map<*, *>).filterKeys { key -> key in setOf("id", "title", "authors") } }, projected["items"])
        }
        for (query in listOf("sort=recently_added", "sort=series&seriesId=3", "sort=series&series=fixture", "sort=title&libraryId=1", "sort=title&readStatus=reading", "ids=1", "sort=title&futureFilter=1")) {
            assertEquals("scoped/rich reply $query", full, CatalogPageDecoder.decode("/koreader/plugin/catalog/books?$query", body))
        }
        assertEquals(full, CatalogPageDecoder.decode("/koreader/plugin/catalog/sections/authors?sort=title", body))
    }
    @Test fun asciiFastPathPreservesThePreviousUnicodeLetterRule() {
        fun previous(text: String?): String {
            val folded = java.text.Normalizer.normalize(text.orEmpty().trim(), java.text.Normalizer.Form.NFD)
                .replace(Regex("\\p{M}+"), "").uppercase(java.util.Locale.ROOT)
            return folded.firstOrNull()?.takeIf { it in 'A'..'Z' }?.toString() ?: "#"
        }
        val inputs = (0..127).map { it.toChar()+"é suffix" } +
            listOf(null, "", "  à title", "ß", "İ", "ı", "名 Author", "\u0301A", "Ａ", "💡", "A\u0301", "é")
        for (input in inputs) assertEquals("letter $input", previous(input), BulkCatalog.letter(input))
    }
    @Test fun ignoredTreesStillValidateSyntaxNestingAndTrailingInput() {
        for (text in listOf("""{"items":[{"id":1,"ignored":{"bad" 5}}]}""",
            """{"items":[{"id":1,"ignored":[1,2,]}]}""", body+" trailing",
            """{"items":[{"id":1,"ignored":"""+"[".repeat(42)+"0"+"]".repeat(42)+"}]}") ) {
            try { LuaValue.fromJsonRows(text, setOf("id")); fail("invalid ignored JSON accepted") }
            catch (_: Exception) { }
        }
    }
}
