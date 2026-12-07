// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
#include <stdbool.h>
// One outstanding data timer per peer. Keepalives do not arm it, continued TX
// does not postpone it, and only authenticated fresh RX cancels it.
static inline void booksync_wg_data_sent(uint32_t* deadline,uint32_t now,bool data,uint32_t jitter){
 if(data&&!*deadline){*deadline=now+15000+jitter%334;if(!*deadline)*deadline=1;}
}
static inline void booksync_wg_received(uint32_t* deadline){*deadline=0;}
static inline bool booksync_wg_recovery_due(uint32_t* deadline,uint32_t now){
 if(!*deadline||(int32_t)(now-*deadline)<0)return false;*deadline=0;return true;
}

static inline void booksync_wg_recovery_retry(uint32_t* deadline,uint32_t now){
 *deadline=now+5000;if(!*deadline)*deadline=1;
}
