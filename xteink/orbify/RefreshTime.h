// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <cstdint>
#include <string>
namespace OrbifyRefreshTime {
void configured();
std::string done(uint32_t when);
}
