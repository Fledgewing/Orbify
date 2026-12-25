// SPDX-License-Identifier: MIT
#pragma once
// SdFat's non-Arduino PrintBasic header references this Arduino tag type.
class __FlashStringHelper;

#include <chrono>
inline unsigned long millis(){return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();}

