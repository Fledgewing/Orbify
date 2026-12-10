package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.LuaValue

/** Global ordering replies contribute IDs and letter keys, never canonical rich
 * metadata. Parse only those columns; scoped/contextual and hydration replies
 * retain their complete model. Protocol decisions remain inside this adapter. */
internal object CatalogPageDecoder {
    private val ordering = setOf("title", "author", "published", "recently_read", "series")
    private val queryKeys = setOf("sort", "order", "buckets", "page", "size")
    private val columns = setOf("id", "title", "authors")

    fun decode(path: String, text: String, full: (String) -> Any? = LuaValue::fromJson,
        projected: (String, Set<String>) -> Any? = LuaValue::fromJsonRows): Map<*, *>? {
        val (endpoint, encoded) = MirrorLogic.splitPath(path)
        val query = MirrorLogic.parseQuery(encoded)
        val ranks = endpoint == "/koreader/plugin/catalog/books" && query["sort"] in ordering &&
            query.keys.all { it in queryKeys }
        val index = endpoint in setOf("/koreader/plugin/catalog/sections/authors", "/koreader/plugin/catalog/sections/series") &&
            query["sort"] == "name_desc" && query.keys.all { it in setOf("sort", "page", "size") }
        return (if (ranks) projected(text, columns) else if (index) projected(text, setOf("id")) else full(text)) as? Map<*, *>
    }
}
