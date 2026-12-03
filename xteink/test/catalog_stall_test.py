#!/usr/bin/env python3
"""Real Pro catalog path at the recorded heap, including blocked manifest IO.

Firmware diagnostics and request bytes remain in memory. No account, address,
URL, or raw device log is printed or retained.
"""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).parent / "e2e"))
from sim import SdCard, SILENT_REBOOT_MAGIC


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        self.failed = True


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        while True:
            first = self.rfile.readline()
            if not first:
                return
            path = first.split(b" ")[1]
            while self.rfile.readline() not in (b"\r\n", b""):
                pass
            page = {"items": [], "total": 0, "size": 100, "sections": []}
            if b"/manifest?" in path:
                second = b"cursor=" in path
                self.server.pages.append((time.monotonic(), second))
                page = {"items": [], "hasNext": False, "nextCursor": None}
                if not second:
                    page = {"items": [{"id": n, "title": "Fixture " + str(n),
                                       "padding": str(n) + "x" * 500} for n in range(1, 201)],
                            "hasNext": True, "nextCursor": "next"}
                    size = len(json.dumps(page, separators=(",", ":")).encode())
                    assert size <= 108 * 1024
                    page["items"][0]["padding"] += "x" * (108 * 1024 - size)
            body = json.dumps(page, separators=(",", ":")).encode()
            self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                             + str(len(body)).encode() + b"\r\n\r\n" + body)
            self.wfile.flush()


def run(program, blocked, memory_wait=False, slow=False):
    with Server(("localhost", 0), Handler) as server, tempfile.TemporaryDirectory() as directory:
        server.pages = []
        server.failed = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        card = SdCard(Path(directory), "http://" + socket.gethostbyname("localhost") + ":"
                      + str(server.server_address[1]),
                      {"username": secrets.token_hex(16), "password": secrets.token_hex(16)})
        folder = card.crosspoint / "orbify"
        folder.mkdir()
        (folder / "mirror.request").write_text("1\n")
        env = dict(os.environ, CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC), CROSSPOINT_SIM_SILENT_REBOOT_TARGET="36", CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD="0", SDL_VIDEODRIVER="dummy", SDL_RENDER_DRIVER="software",
                   ORBIFY_SIM_HEAP="w0:28392/16372", ORBIFY_SIM_CONNECTED_LOAD="measured",
                   ORBIFY_SIM_PROFILE_BUDGET="x4-pro", CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD="4096",
                   CROSSINK_SIMULATOR_PSRAM_TOTAL="8388608", CROSSINK_SIMULATOR_PSRAM_FREE="7448220",
                   CROSSINK_SIMULATOR_PSRAM_LARGEST="7380444", ORBIFY_SIM_TLS_PEAK_BYTES="65536",
                   CROSSPOINT_SIM_INPUT_SCRIPT="36000:QUIT" if blocked else "20000:QUIT")
        if slow:
            env["ORBIFY_SIM_MANIFEST_WRITE_MS"] = "40"
        if memory_wait:
            env["ORBIFY_SIM_HEAP_DELAY_MS"] = "180000"
            env["CROSSPOINT_SIM_INPUT_SCRIPT"] = "126000:QUIT"
        if blocked:
            env["ORBIFY_SIM_BLOCK_MANIFEST_WRITE"] = "1"
        proc = subprocess.Popen([str(program.resolve())], cwd=directory, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            raw, _ = proc.communicate(timeout=134 if memory_wait else 44 if blocked else 28)
        except subprocess.TimeoutExpired:
            proc.kill()
            raw, _ = proc.communicate()
        output = raw.decode(errors="replace")
        assert not server.failed, "loopback failed (details suppressed)"
        heaps = re.findall(r"Heap (?:before|after) bulk HTTP[^\n]*?internal free=(\d+) largest=(\d+)", output)
        if not memory_wait:
            assert heaps and all(int(block) == 16372 for _, block in heaps), "recorded fragmentation not exercised"
            assert 26000 <= int(heaps[0][0]) <= 29000, "recorded available internal RAM not exercised"
            assert "SIMNETWORK measured connected heap" in output, "connected fixture missing"
        assert "SIMRESOURCE allocation denied" not in output, "unexpected allocation failure"
        if memory_wait:
            assert not server.pages, "request started during memory wait"
            assert "Full refresh state: Waiting for memory" in output
            assert output.count("bulk admission waiting:") == 1, "repeated or missing wait reason"
            assert (folder / "refresh.status").read_text() == "Paused: not enough working memory. Start over to retry"
            assert (folder / "mirror.request").exists(), "memory failure lost refresh intent"
            print("catalog stall: permanent memory wait ends at 120 s with an explicit reason")
        elif blocked:
            assert "SIMRESOURCE manifest write blocked after first HTTP page" in output, "fault not reached"
            assert "Catalog storage waiting: step=catalog serialization timeoutMs=30000" in output, "missing named wait reason"
            assert output.count("Catalog storage waiting: step=catalog serialization") == 1, "wait reason repeated"
            assert output.count("Catalog storage timed out:") == 1, "missing bounded storage timeout"
            elapsed = re.search(r"Catalog storage timed out: step=catalog serialization elapsedMs=(\d+)", output)
            assert elapsed and 30000 <= int(elapsed[1]) <= 40000, "storage deadline not bounded"
            assert len(server.pages) == 1, "failed page cursor advanced or retried"
            assert (folder / "mirror.request").exists(), "refresh intent lost"
            assert not (card.crosspoint / "orbify-catalog/bulk/a/manifest.state").exists(), "partial page committed"
            assert (folder / "refresh.status").read_text().startswith("Paused: catalog storage timed out"), "wrong failure state"
            assert "Full refresh progress: 1%" in output, "discovery stayed at zero"
            print("catalog stall: blocked post-page write stops at 30 s, names its step, retains checkpoint")
        else:
            assert len(server.pages) >= 2 and server.pages[1][1], "first manifest page did not advance"
            assert "Full refresh progress: 15%" in output, "manifest phase did not finish"
            if slow:
                assert "Bulk manifest saved: rows=" in output, "healthy slow storage had no checkpoint heartbeat"
            print("catalog stall: 200-row/108-KiB page advances at recorded connected heap")
        assert proc.returncode == 0, "simulator failed (diagnostics suppressed)"
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--blocked-only", action="store_true")
    parser.add_argument("--memory-only", action="store_true")
    parser.add_argument("--slow-only", action="store_true")
    args = parser.parse_args()
    if args.slow_only:
        run(args.program, False, slow=True)
    elif args.memory_only:
        run(args.program, False, memory_wait=True)
    else:
        if not args.blocked_only:
            run(args.program, False)
        run(args.program, True)
