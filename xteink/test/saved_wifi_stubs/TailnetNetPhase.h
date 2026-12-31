// SPDX-License-Identifier: MIT
#pragma once
inline unsigned joinedCalls = 0;
inline void tailnet_wifi_joined() { ++joinedCalls; }
