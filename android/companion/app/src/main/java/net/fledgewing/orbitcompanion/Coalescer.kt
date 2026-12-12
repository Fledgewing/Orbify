package net.fledgewing.orbitcompanion

/** Joins requests that are still waiting for one queued run. [offer] returns true when the
 * caller must enqueue that run; the run calls [take] when it starts, which keeps the newest
 * request and every waiter, and lets the next request enqueue a fresh run. */
class Coalescer<T, R> {
    private var request: T? = null
    private var pending = false
    private val waiters = ArrayList<(R) -> Unit>()
    @Synchronized fun offer(value: T, waiter: (R) -> Unit): Boolean {
        request = value; waiters.add(waiter)
        if (pending) return false
        pending = true
        return true
    }
    @Synchronized fun take(): Pair<T, List<(R) -> Unit>> {
        check(pending)
        @Suppress("UNCHECKED_CAST")
        val taken = (request as T) to waiters.toList()
        request = null; waiters.clear(); pending = false
        return taken
    }
}
