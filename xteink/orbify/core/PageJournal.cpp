// SPDX-License-Identifier: GPL-3.0-or-later
#include "PageJournal.h"
#include <cstdio>
#if !defined(CROSSINK_TAILNET_TLS_PSRAM) || CROSSINK_TAILNET_TLS_PSRAM
namespace orbify::bulk {
bool readJsonRange(Files& files,const std::string& path,uint32_t offset,uint32_t length,JsonDocument& out) {
 // Read just the indexed logical value, never the enclosing manifest segment.
 // A const input makes ArduinoJson copy strings before this PSRAM scratch dies.
 auto* allocator=out.allocator();auto* bytes=static_cast<char*>(allocator->allocate(length?length:1));
 if(!bytes)return false;
 const bool ok=files.readRange(path,bytes,offset,length)&&!deserializeJson(out,static_cast<const char*>(bytes),length)&&!out.overflowed();
 allocator->deallocate(bytes);return ok;
}
namespace {
struct Header {
  uint32_t key, value;
};
struct Segment {
  uint32_t magic, count;
};
constexpr uint32_t MAGIC = 0x42535031;
} // namespace
std::string PageJournal::segment(uint32_t n,uint32_t epoch){char path[48];std::snprintf(path,sizeof(path),"page-journal/%c/%u",epoch?'b':'a',unsigned(n));return path;}
bool PageJournal::publishHead(uint32_t n,uint32_t epoch){char value[32];std::snprintf(value,sizeof(value),"%u %u",unsigned(n),unsigned(epoch));return disk.write("page-journal/head",value);}
void PageJournal::prune(const Key &prefix) {
  for (auto it = table.lower_bound(prefix);
       it != table.end() && it->first.compare(0, prefix.size(), prefix) == 0;)
    it = table.erase(it);
}
void PageJournal::reset() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  abortBatch();
  table.clear();
  head = epoch = 0;
  loaded = false;
  ++revision;
}
bool PageJournal::initialize() {
  if (loaded)
    return true;
  std::string saved;
  if (disk.exists("page-journal/head")) {
    if (!disk.read("page-journal/head", saved))
      return false;
    char *end = nullptr;
    head = strtoul(saved.c_str(), &end, 10);
    if (end == saved.c_str())
      return false;
    epoch = *end ? strtoul(end, nullptr, 10) : 0;
    if (epoch > 1)
      return false;
  }
  for (uint32_t n = 0; n < head; ++n) {
    const auto p = segment(n,epoch);
    Segment h{};
    if (!disk.readRange(p, &h, 0, sizeof(h)) || h.magic != MAGIC)
      return false;
    size_t offset = sizeof(h), bytes = disk.size(p);
    for (uint32_t i = 0; i < h.count; ++i) {
      Header row{};
      if (!disk.readRange(p, &row, offset, sizeof(row)) || !row.key ||
          row.key > 4096)
        return false;
      offset += sizeof(row);
      if (offset > bytes || row.key > bytes - offset)
        return false;
      Key name{IndexAllocator<char>(allocator)};
      name.resize(row.key);
      if (!disk.readRange(p, name.data(), offset, row.key))
        return false;
      offset += row.key;
      if (row.value != DELETED &&
          (offset > bytes || row.value > bytes - offset))
        return false;
      if (row.value == DELETED && name.back() == '/')
        prune(name);
      table.insert_or_assign(std::move(name),
                             Entry{n, uint32_t(offset), row.value});
      if (row.value != DELETED)
        offset += row.value;
    }
    if (offset != bytes)
      return false;
  }
  loaded = true;
  return true;
}
bool PageJournal::legacyExists(const std::string &p) {
  for (auto slash = p.find('/'); slash != std::string::npos;
       slash = p.find('/', slash + 1)) {
    const auto parent = p.substr(0, slash + 1);
    auto name = key(parent);
    auto it = table.find(name);
    if (it == table.end())
      it = table
               .emplace(std::move(name),
                        Entry{UINT32_MAX, 0,
                              disk.parentExists(parent) ? 0u : DELETED})
               .first;
    if (it->second.length == DELETED)
      return false;
  }
  return disk.exists(p);
}
bool PageJournal::locate(const std::string &p, Entry &out) {
  auto name = key(p);
  if (batching && writer == thread()) {
    auto at = changes.find(name);
    if (at != changes.end()) {
      out = at->second;
      return true;
    }
  }
  if (batching && writer == thread())
    for (auto slash = p.find('/'); slash != std::string::npos;
         slash = p.find('/', slash + 1)) {
      auto t = changes.find(key(p.substr(0, slash + 1)));
      if (t != changes.end() && t->second.length == DELETED) {
        out = t->second;
        return true;
      }
    }
  auto at = table.find(name);
  if (at != table.end()) {
    out = at->second;
    return true;
  }
  // Prefix tombstones shadow files from the legacy layout after a reset.
  for (auto slash = p.find('/'); slash != std::string::npos;
       slash = p.find('/', slash + 1)) {
    auto prefix = key(p.substr(0, slash + 1));
    if (batching && writer == thread()) {
      auto t = changes.find(prefix);
      if (t != changes.end() && t->second.length == DELETED) {
        out = t->second;
        return true;
      }
    }
    auto t = table.find(prefix);
    if (t != table.end() && t->second.length == DELETED) {
      out = t->second;
      return true;
    }
  }
  return false;
}
bool PageJournal::range(const Entry &e, void *out, size_t offset, size_t n) {
  if (e.length == DELETED || offset > e.length || n > e.length - offset)
    return false;
  if (!n)
    return true;
  if (e.segment == head) {
    if (e.offset + offset + n > pending.size())
      return false;
    if (n)
      memcpy(out, pending.data() + e.offset + offset, n);
    return true;
  }
  return disk.readRange(segment(e.segment,epoch), out, size_t(e.offset) + offset, n);
}
bool PageJournal::readRange(const std::string &p, void *out, size_t offset,
                            size_t n) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!initialize())
    return false;
  Entry e{};
  return locate(p, e) ? range(e, out, offset, n)
                      : disk.readRange(p, out, offset, n);
}
bool PageJournal::exists(const std::string &p) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!initialize())
    return false;
  Entry e{};
  return locate(p, e) ? e.length != DELETED : legacyExists(p);
}
size_t PageJournal::size(const std::string &p) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!initialize())
    return 0;
  Entry e{};
  return locate(p, e) ? (e.length == DELETED ? 0 : e.length) : disk.size(p);
}
bool PageJournal::read(const std::string &p, std::string &out) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!exists(p))
    return false;
  out.resize(size(p));
  return readRange(p, out.data(), 0, out.size());
}
bool PageJournal::beginBatch() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!initialize() || batching || !disk.beginBatch())
    return false;
  batching = true;
  writer = thread();
  pending.resize(sizeof(Segment));
  records = 0;
  return true;
}
void PageJournal::abortBatch() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  pending.clear();
  changes.clear();
  batching = false;
  disk.abortBatch();
}
bool PageJournal::append(const std::string &p, const void *data, size_t n) {
  if (p.empty() || p.size() > 4096 || n > UINT32_MAX ||
      pending.size() + p.size() + (n == DELETED ? 0 : n) + sizeof(Header) >
          UINT32_MAX)
    return false;
  if (pending.size() > 512 * 1024)
    compact();
  Header h{uint32_t(p.size()), uint32_t(n)};
  auto offset = pending.size();
  pending.resize(offset + sizeof(h) + p.size() + (n == DELETED ? 0 : n));
  memcpy(pending.data() + offset, &h, sizeof(h));
  memcpy(pending.data() + offset + sizeof(h), p.data(), p.size());
  offset += sizeof(h) + p.size();
  if (n != DELETED && n)
    memcpy(pending.data() + offset, data, n);
  changes.insert_or_assign(key(p), Entry{head, uint32_t(offset), uint32_t(n)});
  ++records;
  return true;
}
void PageJournal::compact() {
  Buffer next{IndexAllocator<uint8_t>(allocator)};
  next.resize(sizeof(Segment));
  for (auto &item : changes) {
    auto &e = item.second;
    const auto old = e.offset;
    Header h{uint32_t(item.first.size()), e.length};
    auto at = next.size();
    next.resize(at + sizeof(h) + h.key + (h.value == DELETED ? 0 : h.value));
    memcpy(next.data() + at, &h, sizeof(h));
    memcpy(next.data() + at + sizeof(h), item.first.data(), h.key);
    e.offset = at + sizeof(h) + h.key;
    if (h.value != DELETED && h.value)
      memcpy(next.data() + e.offset, pending.data() + old, h.value);
  }
  pending.swap(next);
  records = changes.size();
}
bool PageJournal::commit() {
  compact();
  Segment h{MAGIC, records};
  memcpy(pending.data(), &h, sizeof(h));
  if (!disk.writeBytes(segment(head,epoch), pending.data(), pending.size()) ||
      !publishHead(head+1,epoch))
    return false;
  for (auto &item : changes)
    if (item.second.length == DELETED && item.first.back() == '/')
      prune(item.first);
  for (auto &item : changes)
    table.insert_or_assign(item.first, item.second);
  ++head;
  ++revision;
  pending.clear();
  changes.clear();
  batching = false;
  return disk.endBatch();
}
bool PageJournal::endBatch() {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!batching || writer != thread())
    return false;
  if (commit())
    return true;
  abortBatch();
  return false;
}
bool PageJournal::writeBytes(const std::string &p, const void *data, size_t n) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  bool one = !batching;
  if (one && !beginBatch())
    return false;
  if (writer != thread() || !append(p, data, n)) {
    if (one)
      abortBatch();
    return false;
  }
  return !one || endBatch();
}
bool PageJournal::erase(const std::string &p) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  bool one = !batching;
  if (one && !beginBatch())
    return false;
  if (!p.empty() && p.back() == '/') {
    auto prefix = key(p);
    for (auto it = changes.lower_bound(prefix);
         it != changes.end() &&
         it->first.compare(0, prefix.size(), prefix) == 0;)
      it = changes.erase(it);
  }
  if (!append(p, nullptr, DELETED)) {
    if (one)
      abortBatch();
    return false;
  }
  return !one || endBatch();
}
bool PageJournal::writeJson(const std::string &p, JsonVariantConst value) {
  const auto length=measureJson(value);Buffer data{IndexAllocator<uint8_t>(allocator)};
  data.resize(length+1);
  return serializeJson(value,reinterpret_cast<char*>(data.data()),data.size())==length&&writeBytes(p,data.data(),length);
}
bool PageJournal::writeRows(const std::string &p, JsonArrayConst rows) {
  size_t length=0;for(auto row:rows)length+=measureJson(row)+1;
  Buffer data{IndexAllocator<uint8_t>(allocator)};data.resize(length+1);size_t at=0;
  for(auto row:rows){at+=serializeJson(row,reinterpret_cast<char*>(data.data()+at),data.size()-at);data[at++]='\n';}
  return at==length&&writeBytes(p,data.data(),length);
}
bool PageJournal::readRow(const std::string &p, uint32_t offset,
                          uint32_t length, JsonDocument &out) {
  std::lock_guard<std::recursive_mutex> guard(mutex);
  if (!initialize())
    return false;
  Entry e{};
  if (!locate(p, e))
    return disk.readRow(p, offset, length, out);
  if (e.length == DELETED || offset > e.length || length > e.length - offset)
    return false;
  return readJsonRange(*this,p,offset,length,out);
}

bool PageJournal::consolidate(
    const std::function<bool()> &cancel,
    const std::function<void(size_t, size_t)> &progress) {
  Table next{std::less<Key>(),
             IndexAllocator<std::pair<const Key, Entry>>(allocator)};
  uint64_t version;
  uint32_t oldEpoch, newEpoch;
  {
    std::lock_guard<std::recursive_mutex> guard(mutex);
    if (!initialize() || batching)
      return false;
    next = table;
    version = revision;
    oldEpoch = epoch;
    newEpoch = epoch ^ 1;
  }
  const std::string prefix=newEpoch?"page-journal/b/":"page-journal/a/";
  if (!disk.erase(prefix))
    return false;
  Buffer bytes{IndexAllocator<uint8_t>(allocator)};
  bytes.resize(sizeof(Segment));
  uint32_t count = 0, number = 0;
  size_t done = 0;
  auto flush = [&] {
    std::lock_guard<std::recursive_mutex> guard(mutex);
    Segment h{MAGIC, count};
    memcpy(bytes.data(), &h, sizeof(h));
    if (!disk.writeBytes(segment(number++,newEpoch), bytes.data(),
                         bytes.size()))
      return false;
    bytes.resize(sizeof(h));
    count = 0;
    return true;
  };
  for (auto it = next.begin(); it != next.end();) {
    if (cancel())
      return false;
    auto &e = it->second;
    if (bytes.size() > 512 * 1024 && !flush())
      return false;
    const auto at = bytes.size();
    Header h{uint32_t(it->first.size()), e.length};
    bytes.resize(at + sizeof(h) + h.key + (h.value == DELETED ? 0 : h.value));
    memcpy(bytes.data() + at, &h, sizeof(h));
    memcpy(bytes.data() + at + sizeof(h), it->first.data(), h.key);
    {
      std::lock_guard<std::recursive_mutex> guard(mutex);
      if (revision != version)
        return true;
      if (h.value != DELETED &&
          !range(e, bytes.data() + at + sizeof(h) + h.key, 0, h.value))
        return false;
    }
    e = {number, uint32_t(at + sizeof(h) + h.key), h.value};
    ++count;
    ++it;
    progress(++done, next.size());
  }
  if (!flush())
    return false;
  {
    std::lock_guard<std::recursive_mutex> guard(mutex);
    if (revision != version || batching)
      return true;
    if (!publishHead(number,newEpoch))
      return false;
    table.swap(next);
    head = number;
    epoch = newEpoch;
    ++revision;
  }
  return disk.erase(oldEpoch?"page-journal/b/":"page-journal/a/");
}
bool PageJournal::readJson(const std::string &p, JsonDocument &out) {
  return exists(p) && readRow(p, 0, size(p), out);
}
} // namespace orbify::bulk
#endif
