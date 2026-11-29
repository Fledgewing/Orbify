"""The refresh gate rejects UI work even when fast, and ignores host scheduling pauses."""
import unittest

from run import assert_refresh_reader_work


class RefreshWorkTest(unittest.TestCase):
    def setUp(self):
        self.log = "\n".join([
            "Page render ms: preview=0 fonts=1 draw=1 display=9 total=11",
            "Catalog request task=orb_catalog",
            "Page render ms: preview=0 fonts=1 draw=1 display=9 total=11",
            "Catalog request task=orb_catalog",
            "Page render ms: preview=0 fonts=1 draw=1 display=9 total=11",
            "Full refresh worker: ok=1 requests=2 elapsedMs=7356",
        ])
        self.requests = [{"path": "/api/v1/koreader/plugin/catalog/books"}] * 2

    def test_host_time_does_not_change_work_verdict(self):
        assert_refresh_reader_work(self.log, self.requests)
        delayed = self.log.replace("total=11", "total=222") + "\nNew max loop duration: 222 ms (activity: 222 ms)"
        assert_refresh_reader_work(delayed, self.requests)

    def test_fast_main_or_render_task_requests_fail(self):
        for task in ("main", "renderTask"):
            with self.subTest(task=task), self.assertRaisesRegex(AssertionError, "outside the refresh worker"):
                assert_refresh_reader_work(self.log.replace("task=orb_catalog", "task=" + task, 1), self.requests)

    def test_missing_task_instrumentation_fails_closed(self):
        with self.assertRaisesRegex(AssertionError, "outside the refresh worker"):
            assert_refresh_reader_work(self.log.replace("Catalog request task=orb_catalog", ""), self.requests)

    def test_worker_and_proxy_receipts_must_match_actual_operations(self):
        with self.assertRaisesRegex(AssertionError, "receipts disagree"):
            assert_refresh_reader_work(self.log.replace("requests=2", "requests=1"), self.requests)
        with self.assertRaisesRegex(AssertionError, "receipts disagree"):
            assert_refresh_reader_work(self.log, self.requests + self.requests[:1])

    def test_worker_success_and_completed_page_turns_are_required(self):
        with self.assertRaisesRegex(AssertionError, "successful refresh worker"):
            assert_refresh_reader_work(self.log.replace("ok=1", "ok=0"), self.requests)
        with self.assertRaisesRegex(AssertionError, "two turns"):
            assert_refresh_reader_work(self.log.replace("Page render ms:", "No render:", 1), self.requests)


if __name__ == "__main__":
    unittest.main()
