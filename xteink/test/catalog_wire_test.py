#!/usr/bin/env python3
"""Capture real X4 Pro simulator catalog HTTP on loopback; never persist wire/log secrets.

Pass main's and the PR's x4-pro-simulator program paths. Both must use the same
AppVersion identity so *all* header bytes (including User-Agent) can be compared.
"""
import argparse
import hashlib
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).parent / "e2e"))
from sim import NetworkBootTarget, SdCard, SILENT_REBOOT_MAGIC, UI_THEME_BOOKORBIT


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        # socketserver's default traceback includes the peer address.
        self.failed = True


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        while True:
            first = self.rfile.readline()
            if not first:
                return
            lines = []
            while True:
                line = self.rfile.readline()
                if line in (b"\r\n", b""):
                    break
                lines.append(line)
            path = first.split(b" ")[1]
            self.server.requests.append((path, (first, *lines, b"\r\n")))
            # Exercise both ordinary Home requests and Full refresh's manifest.
            status = b"401 Unauthorized" if b"manifest" in path else b"200 OK"
            body = b'{"sections":[],"books":[],"total":0}'
            self.wfile.write(b"HTTP/1.1 " + status + b"\r\nContent-Type: application/json\r\nContent-Length: "
                             + str(len(body)).encode() + b"\r\n\r\n" + body)
            self.wfile.flush()


def capture(program, server, bulk, auth_pause=False):
    server.requests = []
    with tempfile.TemporaryDirectory(prefix="catalog-wire-") as directory:
        # Synthetic account only. Firmware logs contain account details: discard
        # stdout/stderr at the source, rather than keeping redacted log artifacts.
        card = SdCard(Path(directory), "http://" + socket.gethostbyname("localhost")
                      + ":" + str(server.server_address[1]),
                      {"username": "wire-fixture", "password": "wire-fixture-password"})
        card.theme(UI_THEME_BOOKORBIT)
        folder = card.crosspoint / "orbify"
        folder.mkdir()
        if bulk:
            (folder / "mirror.request").write_text("1\n")
        env = dict(os.environ, CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC), CROSSPOINT_SIM_SILENT_REBOOT_TARGET="36", CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD="0", SDL_VIDEODRIVER="dummy", SDL_RENDER_DRIVER="software",
                   CROSSINK_SIMULATOR_PSRAM_TOTAL="8388608", CROSSINK_SIMULATOR_PSRAM_FREE="7663980",
                   CROSSINK_SIMULATOR_PSRAM_LARGEST="7602164", ORBIFY_SIM_PROFILE_BUDGET="x4-pro",
                   CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD="4096", ORBIFY_SIM_TLS_PEAK_BYTES="65536",
                   CROSSPOINT_SIM_INPUT_SCRIPT="12000:QUIT")
        if not bulk:
            env.update(CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),
                       CROSSPOINT_SIM_SILENT_REBOOT_TARGET=str(int(NetworkBootTarget.CATALOG)), CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD="0")
        proc = subprocess.Popen([str(program.resolve())], cwd=directory, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            proc.wait(timeout=18)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        assert proc.returncode >= 0, "simulator crashed (output suppressed)"
        requests = list(server.requests)
        if auth_pause and bulk:
            assert sum(b"manifest" in p for p, _ in requests) == 1, "401 was retried"
            status = folder / "refresh.status"
            assert status.read_text() == "Paused: sign in to BookOrbit to reach your server", "wrong 401 pause"
            assert (folder / "mirror.request").exists(), "refresh intent lost"
            assert not (folder / "refresh.retry").exists(), "401 scheduled an automatic retry"
            server.requests = []
            # Reboot must retain the pause rather than starting another auth loop.
            env["CROSSPOINT_SIM_INPUT_SCRIPT"] = "5000:QUIT"
            proc = subprocess.Popen([str(program.resolve())], cwd=directory, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                proc.wait(timeout=9)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            assert not any(b"manifest" in p for p, _ in server.requests), "reboot retried rejected credentials"
            assert status.read_text() == "Paused: sign in to BookOrbit to reach your server", "pause lost on reboot"
        return requests


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("patched", type=Path)
    parser.add_argument("--auth-pause", action="store_true")
    args = parser.parse_args()
    with Server(("localhost", 0), Handler) as server:
        server.failed = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        baseline = capture(args.baseline, server, False) + capture(args.baseline, server, True)
        patched = capture(args.patched, server, False) + capture(args.patched, server, True, args.auth_pause)
        server.shutdown()
        assert not server.failed, "loopback server failed (details suppressed)"
    for label, requests in (("main", baseline), ("PSRAM", patched)):
        assert any(b"manifest" in p for p, _ in requests), label + ": bulk path was not reached"
        assert any(b"manifest" not in p for p, _ in requests), label + ": regular path was not reached"
        for _, wire in requests:
            headers = dict(line.rstrip(b"\r\n").split(b": ", 1) for line in wire[1:-1])
            assert headers.get(b"x-auth-user") == b"wire-fixture", label + ": user header mismatch [redacted]"
            expected = hashlib.md5(b"wire-fixture-password").hexdigest().encode()
            assert headers.get(b"x-auth-key") == expected, label + ": credential header mismatch [redacted]"
    common = {p for p, _ in baseline} & {p for p, _ in patched}
    for path in common:
        before = next(h for p, h in baseline if p == path)
        assert all(before == h for p, h in patched if p == path), "wire request mismatch (values redacted)"
    assert any(b"manifest" in p for p in common), "no common bulk request"
    if args.auth_pause:
        assert sum(b"manifest" in p for p, _ in patched) == 1, "401 was retried"
    print("catalog wire: regular + bulk headers byte-identical, order preserved; auth values [redacted]")


if __name__ == "__main__":
    main()
