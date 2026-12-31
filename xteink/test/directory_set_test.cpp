// SPDX-License-Identifier: GPL-3.0-or-later
#include "DirectorySet.h"
#include <cassert>
#include <cstdio>
int main(){
  orbify::cache::DirectorySet directories;unsigned creates=0;
  for(unsigned n=0;n<10020;++n)assert(directories.ensure(uint8_t(n),[&]{++creates;return true;}));
  assert(creates==256);directories.reset();
  assert(!directories.ensure(17,[&]{++creates;return false;}));
  assert(directories.ensure(17,[&]{++creates;return true;}));
  assert(directories.ensure(17,[&]{++creates;return false;}));assert(creates==258);
  directories.reset();assert(!directories.ensure(17,[]{return false;}));
  puts("PASS cache hash directories: 10020 visits, 256 creates, failure retries and owner/reset invalidation");
}
