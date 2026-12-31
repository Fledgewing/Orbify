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


def prepare_wireguard(source: Path, output: Path) -> Path:
    """Restore the unanswered-data recovery timer in BookSync's fetched fork."""
    text = source.read_text()
    def replace(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise RuntimeError('WireGuard recovery anchor changed')
        text = text.replace(old, new)
    text = '#include "TailnetWgRecovery.h"\n' + text
    replace('static const char *WG_TAG = "wg";',
            'static const char *WG_TAG = "wg";\n// One MicroLink interface; timer slots follow its bounded peer table.\nstatic uint32_t booksync_wg_unanswered[WIREGUARD_MAX_PEERS];')
    replace('\t\tcounter = keypair->sending_counter++;',
            '\t\tcounter = keypair->sending_counter++;\n'
            '\t\tuint32_t* recovery=&booksync_wg_unanswered[wireguard_peer_index((struct wireguard_device*)netif->state,peer)];\n'
            '\t\tif(unpadded_len && !*recovery){uint32_t jitter;wireguard_random_bytes(&jitter,sizeof(jitter));booksync_wg_data_sent(recovery,wireguard_sys_now(),true,jitter);}')
    replace('\twireguard_start_session(peer, true);',
            '\twireguard_start_session(peer, true);\n\tbooksync_wg_received(&booksync_wg_unanswered[wireguard_peer_index(device,peer)]);')
    replace('\t\t\t\t\t\tpeer->last_rx = now;',
            '\t\t\t\t\t\tpeer->last_rx = now;\n\t\t\t\t\t\tbooksync_wg_received(&booksync_wg_unanswered[wireguard_peer_index(device,peer)]);')
    replace('\t\tpeer->valid = false;\n\t\twg_state_unlock();',
            '\t\tpeer->valid = false;\n\t\tbooksync_wg_unanswered[peer_index]=0;\n\t\twg_state_unlock();')
    replace('\t\t\tpeer = peer_alloc(device);',
            '\t\t\tpeer = peer_alloc(device);\n\t\t\tif(peer)booksync_wg_unanswered[wireguard_peer_index(device,peer)]=0;')
    replace('\tkeepalive = should_send_keepalive(peer);',
            '\t// A valid key is not proof that the path still answers. Preserve keys\n'
            '\t// while recovering through DERP; verified DISCO can restore direct UDP.\n'
            '\tif(booksync_wg_recovery_due(&booksync_wg_unanswered[idx],wireguard_sys_now())){\n'
            '\t\tif(peer->handshake_attempts<MAX_TIMER_HANDSHAKES){booksync_wg_recovery_retry(&booksync_wg_unanswered[idx],wireguard_sys_now());\n'
            '\t\t peer->send_handshake=true;ip_addr_set_any(false,&peer->ip);peer->port=0;}\n'
            '\t}\n\tkeepalive = should_send_keepalive(peer);')
    output.parent.mkdir(parents=True, exist_ok=True)
    if not output.exists() or output.read_text() != text:
        output.write_text(text)
    return output
