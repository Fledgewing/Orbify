// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstddef>
#include <cstdint>
namespace OrbifyRefreshAdmission {
// Only an explicit Full refresh or its one pending replacement boot is
// admitted.
void initBootHooks();
bool pendingBoot();
void earlyBoot(bool refreshBoot);
void begin();
void newRequest();
bool ready();
bool active();
bool preparing();
bool failed();
bool presented();
bool parked();
void present(); // main/UI task: paint barrier has completed; may park the C3
                // display
void poll();    // main/UI task: one bounded Preparing frame, then the persisted
                // restart
void cancel();
void workerStarting();
void bindTask();
void finish(); // after all HTTP/JSON frames unwind; stack is kept until reaped
void reaped();
void *stack();
size_t stackBytes();
uint8_t *body();
size_t bodyBytes();
void *jsonAllocate(size_t);
void jsonFree(void *);
void *jsonReallocate(void *, size_t);
bool jsonOwner();
bool jsonOwns(const void *);
} // namespace OrbifyRefreshAdmission
extern "C" bool booksync_refresh_reserved();
