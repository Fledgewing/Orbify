"""Build-local edits of CPU packet copies in the pinned MicroLink, never its checkout."""
from pathlib import Path
import re

# Counted anchors make a pin drift a build error. These sources hand buffers to
# software queues/crypto, then free them; no DMA allocation or stack is changed.
SOURCES = {"ml_net_io.c": 3, "ml_derp.c": 9, "ml_wg_mgr.c": 2}


def prepare(source: Path, output: Path) -> Path:
    text = source.read_text()
    count = len(re.findall(r"\bmalloc\(", text))
    if count != SOURCES[source.name]:
        raise RuntimeError(f"MicroLink packet allocation anchors changed: {source.name}: {count}")
    text = '#include "TailnetPacketMemory.h"\n' + re.sub(r"\bmalloc\(", "tailnet_packet_malloc(", text)
    if source.name == "ml_wg_mgr.c":
        # This generated source is S3-only. S3 always requests a full map;
        # importing an older key for the same address before that map leaves
        # two active peers (NVS omits node_id, so rotation cannot match it).
        # Keep persistent authentication and the C3 cached-start path intact.
        start = "    /* Load cached peers from NVS for fast boot */"
        end = '\n}\n\n/* Once registered:'
        if text.count(start) != 1 or text.count(end) != 1:
            raise RuntimeError("MicroLink peer preload anchors changed")
        before, rest = text.split(start)
        _, after = rest.split(end, 1)
        text = before + "    /* Full-map startup: install only current control-plane peers. */" + end + after
    output.parent.mkdir(parents=True, exist_ok=True)
    if not output.exists() or output.read_text() != text:
        output.write_text(text)
    return output


def prepare_network(source: Path, output: Path) -> Path:
    text=source.read_text()
    anchor='      _buffer = (uint8_t *)malloc(_size);'
    include='#include "NetworkClient.h"'
    if text.count(anchor)!=1 or text.count(include)!=1:
        raise RuntimeError("Arduino NetworkClient RX allocation anchor changed")
    # A framework-only dummy link has no shim. Do not fall back internally
    # when the real shim exists but PSRAM is exhausted.
    text=text.replace(include,include+'\nextern "C" void* tailnet_packet_malloc(size_t) __attribute__((weak));')
    text=text.replace(anchor,'      _buffer = (uint8_t *)(tailnet_packet_malloc ? tailnet_packet_malloc(_size) : malloc(_size));')
    output.parent.mkdir(parents=True,exist_ok=True)
    if not output.exists() or output.read_text()!=text:output.write_text(text)
    return output
