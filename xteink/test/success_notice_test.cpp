// SPDX-License-Identifier: GPL-3.0-or-later
#include "SuccessNotice.h"
#include <cassert>
#include <cstdio>
int main(){
  orbify::refresh::SuccessNotice note;
  assert(!note.visible(1)); // persisted Done at boot is not a new success
  note.completed();
  assert(note.visible(100000)); // first Home may be much later than completion
  assert(note.visible(114999));
  assert(!note.visible(115000)); // expires even if Home never closes
  assert(!note.visible(115001));
  note.completed();assert(note.visible(200000));note.leave();
  assert(!note.visible(200001)); // a second Home view cannot reannounce it
  note.completed();note.leave();assert(note.visible(UINT32_MAX-100)); // not seen before leaving
  assert(!note.visible(14900)); // millis wrap
  puts("PASS one-view success notice, expiration and tick wrap");
}
