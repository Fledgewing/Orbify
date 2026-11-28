// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import java.time.ZoneId

/** Companion-only projection of the existing persisted statistics. Units are %, hours and ms.
 * No model constants pretend to measure a power policy: unseen patterns use pooled rates and
 * explicitly say estimate. Saver and Balanced share JIT Wi-Fi and therefore the same evidence.
 */
object BatteryEstimate {
    /** Exact trailing seven days, clipping observed intervals at the boundary. Unknown gaps and
     * charging are excluded; there is no assumed screen-off time between service sessions. */
    fun usualDays(rows: List<Snap>, now: Long): List<DayTotals> {
        val cutoff = now - 7*86_400_000L
        var on = 0.0
        var off = 0.0
        for ((a,b) in rows.zipWithNext()) {
            if (BatteryStats.gap(a,b) || a.charging) continue
            val minutes = (minOf(now,b.t)-maxOf(cutoff,a.t)).coerceAtLeast(0)/60_000.0
            if (a.screen) on += minutes else off += minutes
        }
        return listOf(DayTotals(0,screenMin=on,standbyMin=off))
    }

    /** Existing Settings consumer contract: three ready-to-draw preset rows, no Lua math. */
    fun modeRows(snapshot: Map<String, Any?>, limit: Int = 3): Map<String, Any?> {
        val ids = mapOf("battery-saver" to "saver", "balanced" to "balanced", "always-up-to-date" to "current")
        val modes = (snapshot["modes"] as? List<*>).orEmpty().mapNotNull { it as? Map<*, *> }
        val rows = modes.take(limit.coerceIn(1,3)).map { mode ->
            val hours = (mode["hours_usual_use"] as? Number)?.toDouble()
            val estimated = mode["estimated"] == true
            val duration = hours?.let {
                val whole = it.toLong()
                when {
                    it < 1 -> "${(it*60).toInt()} min"
                    whole < 24 -> "$whole h"
                    else -> "${whole/24} d ${whole%24} h"
                }
            }
            val text = if (duration == null) "Estimate available after measured use" else
                "≈ $duration at your usual use" + if (estimated) " (estimate: Wi-Fi pattern not measured yet)" else ""
            mapOf("id" to ids[mode["id"]], "text" to LuaValue.str(text), "hours_usual_use" to hours,
                "measured" to (hours != null && !estimated), "estimated" to estimated, "reason" to mode["reason"])
        }
        return mapOf("items" to rows, "freshness" to snapshot["freshness"])
    }

    /** Observed charge sessions, newest first. No extrapolation across service/clock gaps. */
    fun charges(segments: List<Segment>, last: Snap?): List<Map<String, Any?>> {
        // Merge contiguous charging segments split by a radio/settings change; never bridge gaps.
        val charges = mutableListOf<Map<String, Any?>>()
        var start: Segment? = null
        var end: Segment? = null
        fun finish() {
            val a = start ?: return
            val b = end!!
            if (a.startPct >= 0 && b.endPct >= a.startPct && b.end > a.start)
                charges += mapOf("start" to a.start, "end" to b.end, "from_pct" to a.startPct,
                    "to_pct" to b.endPct, "hours" to (b.end-a.start)/3_600_000.0,
                    "ongoing" to (last?.charging == true && b.end == segments.lastOrNull()?.end))
            start = null; end = null
        }
        for (s in segments) {
            if (s.key.state != PowerState.CHARGING || (end != null && end!!.end != s.start)) finish()
            if (s.key.state == PowerState.CHARGING) { if (start == null) start = s; end = s }
        }
        finish()
        return charges.takeLast(5).reversed()
    }

    /** Keep five sessions across pruning, including a raw suffix of an already archived charge. */
    fun retainCharges(saved: List<Map<String, Any?>>, recent: List<Map<String, Any?>>): List<Map<String, Any?>> {
        fun number(row: Map<String,Any?>, field: String) = (row[field] as? Number)?.toLong()
        fun identity(row: Map<String,Any?>): Pair<Long,Int>? {
            val start = number(row,"start") ?: return null
            val from = number(row,"from_pct") ?: return null
            return start to from.toInt()
        }
        val retained = linkedMapOf<Pair<Long,Int>, Map<String,Any?>>()
        val observed = mutableSetOf<Pair<Long,Int>>()
        for (row in saved.asReversed()) identity(row)?.let { retained[it] = row }
        for (row in recent.asReversed()) {
            val rawKey = identity(row) ?: continue
            val end = number(row,"end")
            val previous = if (rawKey in retained) null else retained.entries.firstOrNull { (key, old) ->
                val oldEnd = number(old,"end")
                val oldTo = number(old,"to_pct")
                val from = rawKey.second.toLong()
                key.first < rawKey.first && oldEnd != null && end != null && rawKey.first <= oldEnd &&
                    from >= key.second && ((end == oldEnd && number(row,"to_pct") == oldTo) ||
                    (old["ongoing"] == true && end >= oldEnd && oldTo != null && from <= oldTo))
            }
            val key = previous?.key ?: rawKey
            val value = if (previous == null) row else row + mapOf(
                "start" to key.first, "from_pct" to previous.value["from_pct"],
                "hours" to (number(row,"end")!!-key.first)/3_600_000.0,
                "ongoing" to (previous.value["ongoing"] == true && row["ongoing"] == true))
            retained.remove(key)
            retained[key] = value
            observed += key
        }
        return retained.entries.toList().takeLast(5).reversed().map { (key,row) ->
            if (key in observed) row else row + ("ongoing" to false)
        }
    }

    fun snapshot(totals: Map<String, Sums>, days: List<DayTotals>, last: Snap?, segments: List<Segment>,
                 now: Long, zone: ZoneId, usualDays: List<DayTotals>? = null,
                 recentCharges: List<Map<String, Any?>>? = null): Map<String, Any?> {
        fun sums(vararg cats: String): Sums? = cats.mapNotNull { totals[it] }.reduceOrNull { a, b -> a+b }
        fun on(pattern: String? = null): Rate? {
            // Historical screen-on includes both a foreground book and other interactive time.
            val suffix = pattern?.let { "|wifi_mode=$it" }.orEmpty()
            return BatteryStats.rate("screen-on", sums("reading$suffix", "awake$suffix"))
        }
        fun standby(pattern: String? = null) = ("standby" + pattern?.let { "|wifi_mode=$it" }.orEmpty()).let { BatteryStats.rate(it, totals[it]) }
        fun rate(r: Rate?): Map<String, Any?> = mapOf("pct_per_hour" to r?.takeIf { it.shown }?.pctPerH,
            "standard_error" to r?.takeIf { it.shown }?.se, "hours_measured" to (r?.hours ?: 0.0),
            "missing" to (r?.missing ?: if (r == null) "No measurements yet" else null))
        val today = BatteryStats.day(now, zone)
        val recent = usualDays ?: days.filter { it.day in (today-6)..today }
        val share = BatteryStats.onShare(recent)
        val level = last?.level?.takeIf { it in 0..100 && last.t <= now }
        val screenOn = on()
        val asleep = standby()
        val usual = BatteryStats.hoursLeft(level ?: -1, share, screenOn, asleep)
        val modes = listOf("battery-saver" to "jit", "balanced" to "jit", "always-up-to-date" to "always_on").map { (id, pattern) ->
            val measuredOn = on(pattern)?.takeIf { it.shown }
            val measuredOff = standby(pattern)?.takeIf { it.shown }
            val estimated = measuredOn == null || measuredOff == null
            mapOf("id" to id, "wifi_pattern" to pattern, "estimated" to estimated,
                "reason" to if (estimated) "Wi-Fi pattern not measured; pooled rates used" else null,
                "hours_usual_use" to BatteryStats.hoursLeft(level ?: -1, share, measuredOn ?: screenOn, measuredOff ?: asleep))
        }
        return display(mapOf("level" to level, "charging" to last?.charging, "screen_on" to rate(screenOn),
            "standby" to rate(asleep), "charging_rate" to rate(BatteryStats.rate("charging", totals["charging"])),
            "usual_use" to mapOf("screen_on_percent" to share?.times(100), "window_days" to 7,
                "hours_observed" to recent.sumOf { it.screenMin+it.standbyMin }/60,
                "missing" to if (share == null) "Needs 24 h of observed use" else null),
            "breakdowns" to listOf(
                Triple("reading|content=text","Text","reading"), Triple("reading|content=comic","Comics","reading"),
                Triple("reading|content=pdf","PDF","reading"), Triple("reading|wifi_mode=off_reading","Wi-Fi off while reading","reading"),
                Triple("reading|wifi_mode=jit","Wi-Fi just in time","reading"), Triple("reading|light=on","Front light on","reading"),
                Triple("reading|light=off","Front light off","reading"), Triple("standby|wifi_mode=always_on","Wi-Fi always on","standby"),
                Triple("standby|wifi_mode=jit","Wi-Fi just in time","standby"), Triple("standby|wifi_mode=off_reading","Off while reading mode","standby")
            ).mapNotNull { (key,title,group) -> BatteryStats.rate(key,totals[key])?.takeIf { it.shown }?.let {
                rate(it) + mapOf("title" to title,"group" to group)
            } },
            "hours_usual_use" to usual, "hours_reading_nonstop" to BatteryStats.hoursLeftAt(level ?: -1, screenOn),
            "hours_standby_only" to BatteryStats.hoursLeftAt(level ?: -1, asleep),
            "pct_used_per_day" to days.filter { it.day in (today-13)..today }.sortedBy { it.day }.map {
                mapOf("day" to it.day, "used_pct" to it.usedPct, "screen_on_minutes" to it.screenMin+it.chargingScreenMin, "charges" to it.charges, "full_refreshes" to it.full)
            }, "recent_charges" to (recentCharges ?: charges(segments,last)).take(5), "modes" to modes,
            "freshness" to mapOf("saved" to (last != null), "origin" to "local-device", "at" to last?.t)), zone, now)
    }
    /** Join only the bounded local-day window; KOReader owns page meaning and
     * refresh counts remain the companion's recorded full-refresh events. */
    fun withDailyPages(data: Map<String, Any?>, pages: Map<Long,Long>?, zone: ZoneId, now: Long): Map<String,Any?> {
        val days=(data["pct_used_per_day"] as? List<*>).orEmpty().takeLast(14).mapNotNull { it as? Map<*,*> }
        val enriched=days.map { day ->
            val values=day.entries.associate { it.key.toString() to it.value }
            val epoch=(day["day"] as? Number)?.toLong()
            if (pages != null && epoch != null && pages.containsKey(epoch)) values + ("pages" to pages[epoch]) else values
        }
        return display(data + ("pct_used_per_day" to enriched),zone,now)
    }
    /** Bounded presentation snapshot: UI selects rows, never aggregates or formats measurements. */
    internal fun display(data: Map<String, Any?>, zone: ZoneId, now: Long): Map<String, Any?> {
        fun number(v: Any?) = (v as? Number)?.toDouble()?.takeIf { it.isFinite() && it >= 0 }
        fun decimal(v: Any?) = number(v)?.let { String.format(java.util.Locale.ROOT, "%.1f", it) }
        fun duration(v: Any?): String? = number(v)?.let {
            val minutes = (it * 60).toLong()
            when { minutes < 60 -> "$minutes min"; minutes < 1440 -> "${minutes/60} h ${minutes%60} m"
                else -> "${minutes/1440} d ${minutes%1440/60} h" }
        }
        fun rate(key: String): String {
            val r = data[key] as? Map<*, *> ?: emptyMap<Any,Any>()
            val value = decimal(r["pct_per_hour"]) ?: return "— ${r["missing"] ?: "Needs measured use"}"
            return "$value" + (decimal(r["standard_error"])?.let { " ± $it" } ?: " · uncertainty unavailable") + " %/h"
        }
        val usual = duration(data["hours_usual_use"])
        val days = (data["pct_used_per_day"] as? List<*>).orEmpty().takeLast(14).mapNotNull { it as? Map<*, *> }
        val charges = (data["recent_charges"] as? List<*>).orEmpty().take(5).mapNotNull { it as? Map<*, *> }
        val share = data["usual_use"] as? Map<*, *> ?: emptyMap<Any,Any>()
        val modes = (data["modes"] as? List<*>).orEmpty().take(3).mapNotNull { it as? Map<*, *> }
        fun charge(c: Map<*, *>): String {
            val date = (c["start"] as? Number)?.toLong()?.let {
                java.time.Instant.ofEpochMilli(it).atZone(zone).format(java.time.format.DateTimeFormatter.ofPattern("EEE HH:mm", java.util.Locale.ENGLISH))
            } ?: "Date unavailable"
            return "$date · ${c["from_pct"]}% → ${c["to_pct"]}% in ${duration(c["hours"]) ?: "—"}" +
                if (c["ongoing"] == true) " · charging" else ""
        }
        val missing = "— Needs measured use"
        val reading = "${duration(data["hours_reading_nonstop"]) ?: missing} reading non-stop"
        val standby = "${duration(data["hours_standby_only"]) ?: missing} standby only"
        val modeNames = listOf("Battery saver", "Balanced", "Always up to date")
        val modeLines = modes.mapIndexed { i, mode ->
            modeNames[i] + " · " + (duration(mode["hours_usual_use"])?.let { "≈ $it at your usual use" } ?: "Learning · estimate available after measured use") +
                if (mode["estimated"] == true) " (estimate: Wi-Fi pattern not measured yet)" else ""
        }
        val daily = days.asReversed().map { d ->
            val date = (d["day"] as? Number)?.toLong()?.let { java.time.LocalDate.ofEpochDay(it).toString() } ?: "Date unavailable"
            mapOf("text" to LuaValue.str("$date · ${decimal(d["used_pct"]) ?: "—"}% used · ${duration(number(d["screen_on_minutes"])?.div(60)) ?: "—"} screen on" +
                if ((number(d["charges"]) ?: 0.0) > 0) " · charged" else ""),
                "day" to LuaValue.str((d["day"] as? Number)?.toLong()?.let {
                    val day = java.time.LocalDate.ofEpochDay(it)
                    when (it) { BatteryStats.day(now,zone) -> "Today"; BatteryStats.day(now,zone)-1 -> "Yesterday"
                        else -> day.format(java.time.format.DateTimeFormatter.ofPattern("EEE d MMM",java.util.Locale.ENGLISH)) }
                } ?: "Date unavailable"),
                "used" to LuaValue.str("${decimal(d["used_pct"]) ?: "—"}%"),
                "screen" to LuaValue.str(duration(number(d["screen_on_minutes"])?.div(60)) ?: "—"),
                "pages" to number(d["pages"])?.toLong()?.let { LuaValue.str(it.toString()) },
                "refreshes" to number(d["full_refreshes"])?.toLong()?.let { LuaValue.str("$it full") },
                "charged" to ((number(d["charges"]) ?: 0.0) > 0),
                "graph_fraction" to ((number(d["used_pct"]) ?: 0.0)/(days.maxOfOrNull { number(it["used_pct"]) ?: 0.0 } ?: 0.0).coerceAtLeast(1.0)).coerceIn(0.0,1.0),
                "fraction" to ((number(d["used_pct"]) ?: 0.0)/100).coerceIn(0.0,1.0))
        }
        val overview = listOf(reading, standby,
            "Your usual use: " + (decimal(share["screen_on_percent"])?.let { "screen on $it% of the time, last 7 days" } ?: "— ${share["missing"] ?: "Needs 24 h of observed use"}"),
            "Per 100 pages · — Needs tracked page measurements", "Per 100 full refreshes · — Needs tracked refresh measurements",
            "Charging · ${rate("charging_rate")}") + modeLines
        val rates = listOf("Reading · ${rate("screen_on")}", "Standby · ${rate("standby")}", "Charging · ${rate("charging_rate")}",
            "± is one standard error. Reading uses measured screen-on time.",
            "Content, Wi-Fi and front-light breakdowns · — Needs grouped measurements")
        // Ready-to-draw detail rows: missing evidence is omitted, never a fake zero.
        fun detail(section: String, title: String, value: String, sub: String? = null) =
            mapOf("section" to LuaValue.str(section), "title" to LuaValue.str(title),
                "value" to LuaValue.str(value), "sub" to sub?.let(LuaValue::str))
        val overviewDetails = buildList {
            duration(data["hours_reading_nonstop"])?.let { add(detail("How the estimate is made", "If you read text non-stop", it,
                "${number(data["level"])?.toInt() ?: "—"}% ÷ reading ${rate("screen_on")}")) }
            duration(data["hours_standby_only"])?.let { add(detail("How the estimate is made", "In standby only", it,
                "${number(data["level"])?.toInt() ?: "—"}% ÷ standby ${rate("standby")}")) }
            decimal(share["screen_on_percent"])?.let { add(detail("How the estimate is made", "Your usual use",
                "screen on $it% of the time", "last 7 days: the share used to blend the two")) }
            if (number((data["charging_rate"] as? Map<*, *>)?.get("pct_per_hour")) != null)
                add(detail("Charging", "Charging rate", rate("charging_rate"), "from your recorded charges"))
            modes.forEachIndexed { i, mode -> duration(mode["hours_usual_use"])?.let {
                add(detail("Modes · at your usual use", modeNames[i], "≈ $it",
                    if (mode["estimated"] == true) "Estimate · Wi-Fi pattern not measured; pooled rates" else "Measured Wi-Fi pattern"))
            } }
        }
        val rateDetails = buildList {
            val breakdowns = (data["breakdowns"] as? List<*>).orEmpty().take(10).mapNotNull { it as? Map<*,*> }
            for ((key,title,section) in listOf(Triple("screen_on","All reading","Reading · screen on, not charging"),
                Triple("standby","All standby","Standby · screen off, not charging"))) {
                if (number((data[key] as? Map<*, *>)?.get("pct_per_hour")) != null) add(detail(section,title,rate(key)))
                for (r in breakdowns.filter { it["group"] == if (key == "screen_on") "reading" else "standby" }) {
                    val value = decimal(r["pct_per_hour"]) ?: continue
                    add(detail(section,r["title"] as? String ?: continue,
                        value + (decimal(r["standard_error"])?.let { " ± $it" } ?: " · uncertainty unavailable") + " %/h"))
                }
            }
        }
        val chargeDetails = charges.map { c ->
            val date = (c["start"] as? Number)?.toLong()?.let {
                java.time.Instant.ofEpochMilli(it).atZone(zone).format(java.time.format.DateTimeFormatter.ofPattern("EEE HH:mm",java.util.Locale.ENGLISH))
            } ?: "Date unavailable"
            mapOf("title" to LuaValue.str(date), "duration" to LuaValue.str((duration(c["hours"]) ?: "Duration unavailable") + if (c["ongoing"] == true) " · charging" else ""),
                "from" to LuaValue.str("${c["from_pct"]}%"), "to" to LuaValue.str("${c["to_pct"]}%"),
                "from_fraction" to ((number(c["from_pct"]) ?: 0.0)/100).coerceIn(0.0,1.0),
                "to_fraction" to ((number(c["to_pct"]) ?: 0.0)/100).coerceIn(0.0,1.0))
        }
        val today = BatteryStats.day(now,zone)
        val week = days.filter { (it["day"] as? Number)?.toLong() in (today-6)..today }
        val used = week.sumOf { number(it["used_pct"]) ?: 0.0 }
        fun lines(values: List<String>) = values.map { LuaValue.str(it) }
        return data + mapOf("display" to mapOf(
            "level" to LuaValue.str(number(data["level"])?.toInt()?.let { "$it%" } ?: "—"),
            "estimate" to LuaValue.str(usual?.let { "≈ $it at your usual use" } ?: "Learning · needs measured use"),
            "narrow_estimate" to LuaValue.str(usual?.let { "≈ $it · usual use" } ?: "Learning · usual use"),
            "page_estimate" to LuaValue.str(usual?.let { "≈ $it left at your usual use" } ?: "Learning · estimate available after measured use"),
            "reading" to LuaValue.str(reading), "standby" to LuaValue.str(standby),
            "reading_rate" to LuaValue.str("Reading · ${rate("screen_on")}"), "standby_rate" to LuaValue.str("Standby · ${rate("standby")}"),
            "charging_rate" to LuaValue.str("Charging · ${rate("charging_rate")}"),
            "used_week" to LuaValue.str(if (week.isEmpty()) "— Needs measured daily use" else "${decimal(used)}% used this week"),
            "last_charge" to LuaValue.str(charges.firstOrNull()?.let { "Last charge · ${charge(it)}" } ?: "— No charges recorded"),
            "overview_details" to overviewDetails, "overview_details_count" to overviewDetails.size,
            "rate_details" to rateDetails, "rate_details_count" to rateDetails.size,
            "charge_details" to chargeDetails, "charge_details_count" to chargeDetails.size,
            "overview" to lines(overview), "overview_count" to overview.size,
            "rates" to lines(rates), "rates_count" to rates.size,
            "daily" to daily, "daily_count" to daily.size,
            "charges" to lines(charges.map { charge(it) }), "charges_count" to charges.size))
    }

}
