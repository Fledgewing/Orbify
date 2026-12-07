// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
namespace orbify::catalog {
// A lower bound is not a total. Leave at least one viewport beyond the loaded
// edge until the source explicitly says the list ends.
inline int listExtent(int known, int loadedEnd, bool more, int visible) {
  return std::max(known, loadedEnd + (known < 0 && more ? std::max(1, visible) : 0));
}
}
