// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#define BOOKSYNC_JOURNAL_RECOVERY 1
#include "BulkCatalog.h"
#include <map>
#include <mutex>
#include <vector>
#include <atomic>
namespace orbify::bulk {
// Immutable, page-sized segments. The head advances only after a complete
// segment is durable; an interrupted page is never visible after reopening.
class PageJournal final : public Files {
  using Key = IndexKey;
  using Buffer = IndexVector<uint8_t>;
  struct Entry {
    uint32_t segment, offset, length;
  };
  using Table = std::map<Key, Entry, IndexLess,
                         IndexAllocator<std::pair<const Key, Entry>>>;
  Files &disk;
  ArduinoJson::Allocator *allocator;
  Table table;
  Buffer pending,readAhead;
  uint32_t readSegment=UINT32_MAX,readEpoch=0,readOffset=0,readCandidate=UINT32_MAX,readEnd=0;
  Table changes;
  uint32_t head = 0, records = 0, epoch = 0, flatSegments = 0;
  uint64_t revision = 0;
  bool loaded = false, batching = false, unpublishedPrepared = false;
  int bypass=-1;std::atomic<bool> disabled{false};
  int quarantineLevel();
  bool hidden(const std::string&);
  uintptr_t writer = 0;
  std::recursive_mutex mutex;
  static constexpr uint32_t DELETED = UINT32_MAX;
  std::string segment(uint32_t n,uint32_t epoch) const;
  bool publishHead(uint32_t n,uint32_t epoch);
  void prune(std::string_view);
  bool initialize();
  // Replays committed segments; with only set, restores just those prefixes.
  bool replay(const std::vector<std::string>* only);
  std::vector<std::string> shelved;
  bool shelf(std::string_view p) const;
  bool compact();
  bool commit();
  bool append(const std::string &, const void *, size_t);
  bool legacyExists(const std::string &);
  bool locate(const std::string &, Entry &);
  bool range(const Entry &, void *, size_t, size_t);

public:
  PageJournal(Files &source, ArduinoJson::Allocator *a)
      : disk(source), allocator(a),
        table(IndexLess(), IndexAllocator<std::pair<const Key, Entry>>(a)),
        pending(IndexAllocator<uint8_t>(a)),readAhead(IndexAllocator<uint8_t>(a)),
        changes(IndexLess(),
                IndexAllocator<std::pair<const Key, Entry>>(a)) {}
  static constexpr const char* BYPASS="page-journal/quarantine";
  bool quarantine(bool active,bool* changed=nullptr);
  bool quarantined()override{std::lock_guard<std::recursive_mutex> guard(mutex);return quarantineLevel()!=0;}
  bool repairQuarantine()override;
  bool deferStageRetirement()const override{return true;}
  bool finishStage();
  void reset();
  uintptr_t thread() const override { return disk.thread(); }
  uint32_t now() const override { return disk.now(); }
  bool room(size_t n) override { return disk.room(n); }
  bool shelve(const std::string &prefix) override;
  bool unshelve() override;
  bool consolidate(const std::function<bool()> &cancel,
                   const std::function<void(size_t, size_t)> &progress);
  bool beginBatch() override;
  bool endBatch() override;
  void abortBatch() override;
  bool read(const std::string &, std::string &) override;
  bool write(const std::string &p, const std::string &s) override {
    return writeBytes(p, s.data(), s.size());
  }
  bool writeBytes(const std::string &, const void *, size_t) override;
  bool writeJson(const std::string &, JsonVariantConst) override;
  bool writeRows(const std::string &, JsonArrayConst) override;
  bool readJson(const std::string &, JsonDocument &) override;
  bool readRow(const std::string &, uint32_t, uint32_t,
               JsonDocument &) override;
  bool readIds(const std::string &p, void *out, size_t n) override {
    return readRange(p, out, 0, n) && size(p) == n;
  }
  uint64_t readOrder(const std::string&) override;
  bool readRange(const std::string &, void *, size_t, size_t) override;
  size_t size(const std::string &) override;
  bool exists(const std::string &) override;
  bool erase(const std::string &) override;
};
} // namespace orbify::bulk
