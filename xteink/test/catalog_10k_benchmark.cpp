// SPDX-License-Identifier: GPL-3.0-or-later
// Full engine, server-order fixtures and a deterministic SD latency model.
#include "BulkCatalog.h"
#ifdef BOOKSYNC_PAGE_JOURNAL
#include "PageJournal.h"
#endif
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <unordered_map>
using namespace orbify::bulk;
struct Heap : ArduinoJson::Allocator {
  struct alignas(std::max_align_t) Header {
    size_t bytes;
  };
  size_t live = 0, peak = 0;
  void *allocate(size_t n) override {
    auto *p = static_cast<Header *>(malloc(sizeof(Header) + n));
    assert(p);
    p->bytes = n;
    live += n;
    peak = std::max(peak, live);
    return p + 1;
  }
  void deallocate(void *p) override {
    if (!p)
      return;
    auto *h = static_cast<Header *>(p) - 1;
    live -= h->bytes;
    free(h);
  }
  void *reallocate(void *p, size_t n) override {
    if (!p)
      return allocate(n);
    auto *h = static_cast<Header *>(p) - 1;
    live -= h->bytes;
    h = static_cast<Header *>(realloc(h, sizeof(Header) + n));
    assert(h);
    h->bytes = n;
    live += n;
    peak = std::max(peak, live);
    return h + 1;
  }
};
struct SD : Files {
  std::map<std::string, std::string> data;
  uint64_t writes = 0, reads = 0, lookups = 0, bytes = 0, budgets = 0;
  double ms = 0, lastBudget = -30000;
  std::string opened;
  bool failHead = false, modern = false;
  bool read(const std::string &p, std::string &out) override {
    ++reads;
    ms += 1;
    auto it = data.find(p);
    if (it == data.end())
      return false;
    out = it->second;
    ms += out.size() / 512.0;
    return true;
  }
  bool readRange(const std::string &p, void *out, size_t offset, size_t n)
#ifdef BOOKSYNC_PAGE_JOURNAL
      override
#endif
  {
    ++reads;
    if (opened != p) {
      opened = p;
      ms += 2;
    }
    ms += n / 512.0;
    auto it = data.find(p);
    if (it == data.end() || offset > it->second.size() ||
        n > it->second.size() - offset)
      return false;
    if (n)
      memcpy(out, it->second.data() + offset, n);
    return true;
  }
  bool write(const std::string &p, const std::string &body) override {
    if (failHead && p == "page-journal/head")
      return false;
    if (!modern || ms - lastBudget >= 30000) {
      ++budgets;
      ms += 300;
      lastBudget = ms;
    }
    ++writes;
    bytes += body.size();
    ms += 20 + 2 + body.size() / 512.0;
    data[p] = body;
    return true;
  }
  bool exists(const std::string &p) override {
    ++lookups;
    ms += 0.2;
    return data.count(p);
  }
  size_t size(const std::string &p) override {
    ++lookups;
    ms += 0.2;
    auto it = data.find(p);
    return it == data.end() ? 0 : it->second.size();
  }
  bool erase(const std::string &p) override {
    for (auto it = data.begin(); it != data.end();)
      if (it->first.find(p) == 0)
        it = data.erase(it);
      else
        ++it;
    return true;
  }
};
static size_t parameter(const std::string &p, const std::string &k,
                        size_t fallback) {
  auto at = p.find(k + "=");
  return at == std::string::npos
             ? fallback
             : strtoul(p.c_str() + at + k.size() + 1, nullptr, 10);
}
int main(int argc, char **argv) {
  bool checkProgress=argc>2 && std::string(argv[2])=="progress";
#ifdef BOOKSYNC_PAGE_JOURNAL
  checkProgress=true;
#endif
  const bool enforce = argc > 2 && std::string(argv[2]) == "budget";
  const size_t total = argc > 1 ? strtoul(argv[1], nullptr, 10) : 10020;
  SD disk;
  Heap heap;
#ifdef BOOKSYNC_PAGE_JOURNAL
  disk.modern = true;
  PageJournal journal(disk, &heap);
  Files &files = journal;
#else
  Files &files = disk;
#endif
  uint64_t requests = 0, manifestRequests = 0, manifestProgress = 0;
  size_t lastRows = 0;
  unsigned shown = 0;
  auto fetch = [&](const std::string &path, JsonDocument &out) {
    ++requests;
#ifdef BOOKSYNC_PAGE_JOURNAL
    disk.opened.clear(); // firmware releases the read handle before each HTTP request
#endif
    auto items = out["items"].to<JsonArray>();
    bool manifest = path.find("/manifest?") != std::string::npos,
         books = path.find("/books?") != std::string::npos;
    size_t count = (manifest || books) ? total : 0;
    if (path.find("readStatus=reading") != std::string::npos ||
        path.find("readStatus=finished") != std::string::npos)
      count = 0;
    const auto size = parameter(path, "size", 100),
               page = parameter(path, "page", 1);
    size_t offset = manifest ? parameter(path, "cursor", 0) : (page - 1) * size;
    for (size_t i = offset; i < std::min(offset + size, count); ++i) {
      auto row = items.add<JsonObject>();
      const size_t id =
          path.find("order=desc") != std::string::npos ? total - i : i + 1;
      row["id"] = id;
      row["title"] = "Synthetic book " + std::to_string(id);
      row["authors"][0] = "Synthetic author";
      row["formats"][0] = "epub";
      row["readStatus"] = "unread";
      row["updatedAt"] = 1;
      row["padding"] = std::string(250, 'x');
    }
    out["total"] = count;
    out["size"] = size;
    out["hasNext"] = offset + size < count;
    if (manifest) {
      ++manifestRequests;
      if (offset + size < count)
        out["nextCursor"] = std::to_string(offset + size);
    }
    return true;
  };
#ifdef BOOKSYNC_PAGE_JOURNAL
  if (argc > 2 && std::string(argv[2]) == "resume") {
    bool cancelled = false;
    Catalog partial(files, &heap);
    partial.observe = [&](const Stats &s) {
      if (s.rows == 7600)
        cancelled = true;
    };
    assert(!partial.refresh(
        "synthetic", fetch, [&] { return cancelled; }, [](unsigned) {}));
    const auto prior = manifestRequests;
    bool first = true;
    Catalog resumed(files, &heap);
    assert(resumed.refresh(
        "synthetic",
        [&](const std::string &p, JsonDocument &d) {
          if (first && p.find("/manifest?") != std::string::npos) {
            assert(parameter(p, "cursor", 0) == 7600);
            first = false;
          }
          return fetch(p, d);
        },
        [] { return false; }, [](unsigned) {}, true));
    assert(!first && manifestRequests - prior == 13);
    std::puts("PASS Start over resumes at durable row 7600");
    return 0;
  }
#endif
  auto began = std::chrono::steady_clock::now();
  {
    Catalog catalog(files, &heap);
    catalog.observe = [&](const Stats &stats) {
      if (stats.rows != lastRows) {
        if(checkProgress)assert(stats.booksSaved==stats.rows);
        ++manifestProgress;
        lastRows = stats.rows;
      }
    };
    bool ok = catalog.refresh(
        "synthetic", fetch, [] { return false; },
        [&](unsigned p) {
          assert(p >= shown);
          shown = p;
        });
    if (!ok) {
      std::fprintf(stderr, "catalog benchmark failed: %s\n",
                   catalog.error.c_str());
      return 1;
    }
    assert(catalog.stats.booksSaved == total && shown == 100);
    JsonDocument reply(&heap);
    assert(catalog.reply("/plugin/catalog/books?sort=title&page=2&size=20",
                         reply));
    assert(reply["items"].size() == 20);
  }
#ifdef BOOKSYNC_PAGE_JOURNAL
  assert(journal.consolidate([] { return false; }, [](size_t, size_t) {}));
  {
    PageJournal restored(disk, &heap);
    Catalog reader(restored, &heap);
    JsonDocument doc(&heap);
    assert(
        reader.reply("/plugin/catalog/books?sort=title&page=2&size=20", doc));
    assert(doc["items"].size() == 20);
  }
#endif
  const double cpu =
      std::chrono::duration<double>(std::chrono::steady_clock::now() - began)
          .count();
  std::printf("books=%zu requests=%llu manifestPages=%llu progressUpdates=%llu "
              "physicalWrites=%llu budgetScans=%llu readCalls=%llu "
              "bytesWritten=%llu peakArena=%zu cpuSeconds=%.3f "
              "sdModelSeconds=%.3f totalModelSeconds=%.3f\n",
              total, (unsigned long long)requests,
              (unsigned long long)manifestRequests,
              (unsigned long long)manifestProgress,
              (unsigned long long)disk.writes, (unsigned long long)disk.budgets,
              (unsigned long long)disk.reads, (unsigned long long)disk.bytes,
              heap.peak, cpu, disk.ms / 1000, cpu + disk.ms / 1000);
  if(enforce && cpu + disk.ms / 1000 >= 600) { std::fprintf(stderr,"FAIL refresh exceeds 600-second SD budget\n"); return 1; }
#ifdef BOOKSYNC_PAGE_JOURNAL
  assert(heap.peak < 6 * 1024 * 1024);
  assert(cpu + disk.ms / 1000 < 600);
  assert(manifestProgress > 40);
#endif
}
