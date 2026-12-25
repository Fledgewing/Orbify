// SPDX-License-Identifier: MIT
// Compile the hardware policy against the host capability allocator.
#include <CrossInkTailnetCuts.h>
#if CROSSINK_TAILNET_TLS_PSRAM && !defined(BOARD_HAS_PSRAM)
#define BOARD_HAS_PSRAM 1
#endif
#include "../shim/TailnetPacketMemory.c"
