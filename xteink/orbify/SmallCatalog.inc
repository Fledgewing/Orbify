// SPDX-License-Identifier: GPL-3.0-or-later
#include <Arduino.h>
#include <HalStorage.h>
#include <WiFi.h>
#include <Logging.h>
#include "CacheStore.h"
#include "HeapFloor.h"
#include "RefreshJournal.h"
#include "Mirror.h"
#include "network/BookOrbitCatalogClient.h"
namespace OrbifyBulk {
namespace {
using namespace orbify::mirror;
bool (*cancelWork)()=nullptr;
bool stop(){return cancelWork && cancelWork();}
FacetQuery facet(const BookOrbitBookQuery& q) {
  return {q.sort,     q.order,  q.readStatus,   q.shelf,        q.query,    q.author,
          q.seriesId, q.series, q.collectionId, q.smartScopeId, q.libraryId};
}
BookOrbitBookQuery query(const FacetQuery& f) {
  BookOrbitBookQuery q;
  q.sort = f.sort;
  q.order = f.order;
  q.readStatus = f.readStatus;
  q.shelf = f.shelf;
  q.query = f.query;
  q.author = f.author;
  q.seriesId = f.seriesId;
  q.series = f.series;
  q.collectionId = f.collectionId;
  q.smartScopeId = f.smartScopeId;
  q.libraryId = f.libraryId;
  return q;
}
void addList(RefreshPlan& plan, const FacetQuery& query) {
  browseQueries(query, [&](const FacetQuery& option) { plan.add(Kind::Books, encodeQuery(option)); });
}
bool step(const Step& current, int pageNumber, RefreshPlan& plan) {
  switch (current.kind) {
    case Kind::Root: {
      std::vector<BookOrbitCatalogSection> sections;
      if (!BookOrbitCatalogClient::fetchRootSections(sections)) return false;
      BookOrbitCatalogCounts counts;
      if (!stop() && OrbifyHeap::roomForRequest("Full refresh counts"))
        BookOrbitCatalogClient::fetchCatalogCounts(counts);
      for (const auto& section : sections) {
        if (isFacetSection(section.id))
          plan.add(Kind::Section, section.id);
        else
          addList(plan, facet(BookOrbitCatalogClient::sectionBookQuery(section.id)));
      }
      plan.add(Kind::Books, encodeQuery(facet(BookOrbitCatalogClient::sectionBookQuery(
                                BookOrbitCatalogClient::WANT_TO_READ_SHELF))));
      return true;
    }
    case Kind::Section: {
      BookOrbitFacetPage page;
      if (!BookOrbitCatalogClient::fetchSectionEntries(current.arg, pageNumber, page)) return false;
      // Read total/size on the first page and enqueue every remaining page up
      // front. hasNext also supports sections which send their entire list
      // without totals.
      if (pageNumber == 1 && page.total >= 0 && page.pageSize > 0) {
        const int pages = std::max(1, (page.total + page.pageSize - 1) / page.pageSize);
        for (int n = 2; n <= pages; ++n) plan.add(Kind::Section, current.arg, n);
      } else if ((page.total < 0 || page.pageSize <= 0) && page.hasNext) {
        plan.add(Kind::Section, current.arg, pageNumber + 1);
      }
      for (const auto& entry : page.entries) addList(plan, facetQuery(current.arg, entry.id, entry.seriesId));
      return true;
    }
    case Kind::Books: {
      FacetQuery f;
      if (!decodeQuery(current.arg, f)) return false;
      BookOrbitBookPage page;
      if (!BookOrbitCatalogClient::fetchBooks(query(f), pageNumber, page)) return false;
      if (pageNumber == 1) {
        // Canonical all-books includes every downloadable catalog book. Its total
        // fixes the number of distinct detail jobs before the data pass starts.
        if (f.query.empty() && f.author.empty() && f.series.empty() && f.seriesId.empty() &&
            f.collectionId.empty() && f.smartScopeId.empty() && f.libraryId.empty() && f.readStatus.empty() &&
            f.shelf.empty())
          plan.expectDetails(std::max(0, page.total));
        const int size = std::max(1, page.pageSize);
        const int pages = std::max(1, (page.total + size - 1) / size);
        for (int n = 2; n <= pages; ++n) plan.add(Kind::Books, current.arg, n, true);
      }
      for (const auto& book : page.books)
        if (book.id > 0) plan.add(Kind::Detail, std::to_string(book.id));
      return true;
    }
    case Kind::Detail: {
      BookOrbitBookDetail detail;
      return BookOrbitCatalogClient::fetchBookDetail(strtoll(current.arg.c_str(), nullptr, 10), detail);
    }
  }
  return false;
}
}
bool refresh(bool fresh,bool (*cancelled)(),const std::function<void(unsigned)>& progress,bool) {
  cancelWork=cancelled;
  constexpr const char* checkpoint="/.crosspoint/orbify/small.state";
  OrbifyMirror::RefreshJournal journal(fresh || !Storage.exists(checkpoint),cancelled);
  RefreshPlan plan(journal);
  if(fresh)Storage.remove(checkpoint);
  char text[512]{};Storage.readFileToBuffer(checkpoint,text,sizeof(text));
  if(!journal.good() || (*text && !plan.restore(text))){OrbifyCache::setStorageStop(Stop::Io);return false;}
  OrbifyCache::setPlanBytes(journal.bytes());
  if(!journal.count(0))plan.add(Kind::Root,"");
  Step current;int page;size_t books=plan.detailsSaved();
  while(!stop() && plan.next(current,page)) {
    if(!OrbifyHeap::roomForBulk()){OrbifyHeap::noteBulkMemoryFailure();return false;}
    if(!step(current,page,plan))return false; // retain the failed item for retry
    if(OrbifyCache::storageStop()!=Stop::None || !journal.good())return false;
    if(current.kind==Kind::Detail)++books;
    plan.advance();
    OrbifyCache::setPlanBytes(journal.bytes());
    const auto saved=plan.checkpoint();HalFile file;
    constexpr const char* temporary="/.crosspoint/orbify/small.state.tmp";
    if(!Storage.openFileForWrite("ORB",temporary,file) || file.write(saved.data(),saved.size())!=saved.size() || !file.sync()){OrbifyCache::setStorageStop(Stop::Io);return false;}
    file.close();Storage.remove(checkpoint);
    if(!Storage.rename(temporary,checkpoint)){OrbifyCache::setStorageStop(Stop::Io);return false;}
    OrbifyMirror::catalogProgress(plan.listsSaved(),plan.listCount(),books);
    // Discovery grows the queue. Publish a bounded first-half estimate as
    // replies land; the runner retains its high-water mark across discoveries.
    const unsigned percent=plan.enumerated()?plan.percent():static_cast<unsigned>(
        std::min<size_t>(49,plan.doneCount()*50/std::max<size_t>(1,plan.total())));
    progress(percent);delay(10);
  }
  LOG_INF("ORB","Small catalog: complete=%d saved=%u requests=%u",plan.finished(),unsigned(plan.savedCount()),unsigned(plan.doneCount()));
  if(plan.finished()){Storage.remove(checkpoint);return true;}
  return false;
}
bool active(){return false;}
std::string generation(){return {};}
uint32_t savedAt(){return 0;}
bool wasObserved(const std::string&,const std::string&){return false;}
void noteObserved(const std::string&,const std::string&){}
bool networkFetch(){return false;}
bool available(const std::string&,bool){return false;}
bool read(const std::string&,JsonVariantConst,JsonDocument&){return false;}
bool detailCurrent(const std::string&,const std::string&){return true;}
void patch(int64_t,JsonObjectConst){}
void dropAll(){Storage.remove("/.crosspoint/orbify/small.state");}
uint64_t bytes(){return 0;}
} // namespace OrbifyBulk
