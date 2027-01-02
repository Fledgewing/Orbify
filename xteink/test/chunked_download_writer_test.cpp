// SPDX-License-Identifier: MIT
#include "ChunkedDownloadWriter.h"
#include <cassert>
#include <chrono>
#include <cstdio>
#include <string>
#include <vector>
#include <unistd.h>

using Writer = orbify::ChunkedDownloadWriter;
static std::vector<uint8_t> payload(size_t size) {
  std::vector<uint8_t> data(size);
  for (size_t i = 0; i < size; ++i) data[i] = uint8_t(i * 71 + i / 256);
  return data;
}

static void equality(size_t size, size_t offset, size_t fragment, bool buffered) {
  const auto input = payload(size);
  std::vector<uint8_t> buffer(Writer::CAPACITY), output(input.begin(), input.begin() + offset);
  std::vector<size_t> ends;
  Writer writer(buffered ? buffer.data() : nullptr, buffer.size());
  writer.reset(offset);
  auto write = [&](const uint8_t* data, size_t length) {
    output.insert(output.end(), data, data + length); ends.push_back(output.size()); return true;
  };
  for (size_t pos = offset; pos < size;) {
    size_t n = std::min(fragment, size - pos);
    assert(writer.append(input.data() + pos, n, write)); pos += n;
  }
  assert(writer.finish(write));
  assert(writer.finish(write)); // no double flush
  assert(output == input);
  if (buffered) for (size_t i = 0; i + 1 < ends.size(); ++i) assert(ends[i] % Writer::CAPACITY == 0);
}

static void benchmark(bool buffered) {
  const auto data = payload(20 * 1024 * 1024 + 71);
  std::vector<uint8_t> buffer(Writer::CAPACITY);
  Writer writer(buffered ? buffer.data() : nullptr, buffer.size());
  char path[] = "/tmp/booksync-download-XXXXXX";
  const int fd = mkstemp(path); assert(fd >= 0); unlink(path);
  size_t calls = 0;
  auto write = [&](const uint8_t* bytes, size_t length) {
    ++calls;
    return ::write(fd, bytes, length) == ssize_t(length) && fsync(fd) == 0;
  };
  const auto start = std::chrono::steady_clock::now();
  for (size_t pos = 0; pos < data.size(); pos += 1024)
    assert(writer.append(data.data() + pos, std::min(size_t(1024), data.size() - pos), write));
  assert(writer.finish(write));
  const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
  assert(lseek(fd, 0, SEEK_SET) == 0);
  std::vector<uint8_t> actual(data.size());
  assert(::read(fd, actual.data(), actual.size()) == ssize_t(actual.size()));
  assert(actual == data); close(fd);
  printf("Host checkpoint benchmark %s: %.0f KB/s, %zu write+fsync calls, %.3f s (20 MiB, 1 KiB transport fragments)\n",
         buffered ? "32 KiB" : "before", data.size() / 1024.0 / seconds, calls, seconds);
}

int main(int argc, char**) {
  for (bool buffered : {false, true})
    for (size_t size : {size_t(0), size_t(511), size_t(32768), size_t(99073)})
      for (size_t fragment : {size_t(1), size_t(997), size_t(1024), size_t(65539)}) {
        equality(size, 0, fragment, buffered);
        if (size > 513) equality(size, 513, fragment, buffered);
      }
  std::vector<uint8_t> buffer(Writer::CAPACITY), input = payload(Writer::CAPACITY + 3), output;
  Writer writer(buffer.data(), buffer.size());
  size_t calls = 0;
  auto fail = [&](const uint8_t*, size_t) { ++calls; return false; };
  assert(!writer.append(input.data(), input.size(), fail));
  assert(!writer.finish(fail) && calls == 1); // a failed checkpoint is never retried implicitly
  writer.reset(0);
  auto write = [&](const uint8_t* p, size_t n) { output.insert(output.end(), p, p + n); return true; };
  // Interrupted HTTP body: flush its exact accepted prefix, then resume at it.
  assert(writer.append(input.data(), 997, write) && writer.finish(write));
  writer.reset(997);
  assert(writer.append(input.data() + 997, input.size() - 997, write) && writer.finish(write));
  assert(output == input);
  writer.reset(0); calls = 0;
  assert(writer.append(input.data(), 3, fail) && !writer.finish(fail) && calls == 1);
  writer.reset(0);
  assert(writer.append(nullptr, 0, write) && !writer.append(nullptr, 1, write));
  puts("PASS chunked download writer: binary equality, aligned chunks, tails, resume, fallback, failed writes/flushes");
  if (argc > 1) { benchmark(false); benchmark(true); }
}
