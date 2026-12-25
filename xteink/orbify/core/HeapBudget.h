// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <stdint.h>
#define BOOKSYNC_WIFI_FREE (60 * 1024u)
#define BOOKSYNC_WIFI_BLOCK (24 * 1024u)
#define BOOKSYNC_CATALOG_FREE (24 * 1024u)
#define BOOKSYNC_CATALOG_BLOCK (4 * 1024u)
#ifdef __cplusplus
namespace orbify::heap {
// Internal, byte-addressable RAM only: PSRAM cannot satisfy the PHY/DMA needs.
constexpr uint32_t WIFI_FREE = BOOKSYNC_WIFI_FREE, WIFI_BLOCK = BOOKSYNC_WIFI_BLOCK;
constexpr uint32_t CATALOG_FREE = BOOKSYNC_CATALOG_FREE, CATALOG_BLOCK = BOOKSYNC_CATALOG_BLOCK;
// Build 967's 16 KiB worker retained at least 8,200 B of stack on S3.
// Keep over 6 KiB against that observed peak; C3 keeps its existing stack.
constexpr uint32_t BULK_MEASURED_STACK = 16 * 1024;
constexpr uint32_t bulkStackBytes(bool psram) { return (psram ? 14 : 16) * 1024; }
constexpr uint32_t BULK_FREE = 12*1024, BULK_BLOCK = 2048;
constexpr uint32_t BULK_PSRAM_FREE = 1024*1024, BULK_PSRAM_BLOCK = 64*1024;
inline bool bulkFits(uint32_t free,uint32_t largest,uint32_t external,uint32_t externalBlock,bool psram) {
  return free >= (psram?BULK_FREE:36*1024) && largest >= (psram?BULK_BLOCK:24*1024) &&
         (!psram || (external>=BULK_PSRAM_FREE && externalBlock>=BULK_PSRAM_BLOCK));
}
// S3 TLS, packet, HTTP body and JSON storage are external. Retain 4 KiB
// for small transport/control and DMA work after the handshake, not startup.
inline bool transferFits(uint32_t free,uint32_t largest,bool psram){return free>=(psram?4u:8u)*1024 && largest>=2048;}
inline bool wifiFits(uint32_t free, uint32_t largest) {
  return free >= WIFI_FREE && largest >= WIFI_BLOCK;
}
inline bool catalogFits(uint32_t free, uint32_t largest) {
  return free >= CATALOG_FREE && largest >= CATALOG_BLOCK;
}
}  // namespace orbify::heap

#endif
