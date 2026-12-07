// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <ArduinoJson.h>
#include "IndexContext.h"
#include <algorithm>
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <new>
#include <string_view>
#include <tuple>
#include <utility>
namespace orbify::bulk {
// Nullable firmware allocators are not STL allocators. Only admitted map nodes
// enter STL; vectors and keys check their own storage before touching it.
inline bool memoryFailure(){indexMemoryFailed=true;return false;}
__attribute__((noinline)) inline void* indexStorage(ArduinoJson::Allocator* a,size_t n){
 void* p=a?a->allocate(n?n:1):std::malloc(n?n:1);if(!p)memoryFailure();return p;
}
__attribute__((noinline)) inline void indexFree(ArduinoJson::Allocator* a,void* p){if(p){if(a)a->deallocate(p);else std::free(p);}}
struct IndexNode {
 ArduinoJson::Allocator* arena;void* data;size_t size;IndexContext* context;IndexNode* previous;
 IndexNode(ArduinoJson::Allocator* a,size_t n):arena(a),data(indexStorage(a,n)),size(n),context(&indexContext()),previous(context->node){context->node=this;}
 ~IndexNode(){context->node=previous;indexFree(arena,data);}
 static void* take(ArduinoJson::Allocator* a,size_t n){
  // A missing permit is a programming error, never a failed heap allocation.
  auto* node=indexContext().node;if(!node||node->arena!=a||!node->data||n>node->size)std::abort();
  auto* p=node->data;node->data=nullptr;return p;
 }
};
template<class T> struct IndexAllocator {
 using value_type=T;ArduinoJson::Allocator* arena=nullptr;
 IndexAllocator()=default;explicit IndexAllocator(ArduinoJson::Allocator* a):arena(a){}
 template<class U>IndexAllocator(const IndexAllocator<U>& a):arena(a.arena){}
 T* allocate(size_t n){if(n>SIZE_MAX/sizeof(T))std::abort();return static_cast<T*>(IndexNode::take(arena,n*sizeof(T)));}
 void deallocate(T* p,size_t){indexFree(arena,p);}
 template<class U>bool operator==(const IndexAllocator<U>& a)const{return arena==a.arena;}
 template<class U>bool operator!=(const IndexAllocator<U>& a)const{return !(*this==a);}
};
template<class T>class IndexVector {
 T* values=emptyPointer();size_t length=0,space=0;bool failed=false;ArduinoJson::Allocator* arena=nullptr;
 static T* emptyPointer(){alignas(T)static unsigned char storage[sizeof(T)];return reinterpret_cast<T*>(storage);}
 bool grow(size_t n){return n<=space||reserve(std::max(n,space&&space<=SIZE_MAX/2?space*2:size_t(8)));}
 public:
 using value_type=T;using iterator=T*;using const_iterator=const T*;
 IndexVector()=default;explicit IndexVector(IndexAllocator<T> a):arena(a.arena){}
 IndexVector(const IndexVector& other):failed(other.failed),arena(other.arena){if(reserve(other.size()))for(const auto& v:other)push_back(v);}
 IndexVector(IndexVector&& other)noexcept{swap(other);}
 ~IndexVector(){clear();if(space)indexFree(arena,values);}
 IndexVector& operator=(const IndexVector& other){if(this!=&other&&reserve(other.size())){clear();for(const auto& v:other)push_back(v);failed=failed||other.failed;}return *this;}
 IndexVector& operator=(IndexVector&& other)noexcept{if(this!=&other){IndexVector temp(std::move(other));swap(temp);}return *this;}
 void swap(IndexVector& other)noexcept{std::swap(values,other.values);std::swap(length,other.length);std::swap(space,other.space);std::swap(failed,other.failed);std::swap(arena,other.arena);}
 bool good()const{return !failed;}
 size_t size()const{return length;}size_t capacity()const{return space;}bool empty()const{return !length;}
 T* data(){return values;}const T* data()const{return values;}
 iterator begin(){return values;}iterator end(){return begin()+length;}
 const_iterator begin()const{return values;}const_iterator end()const{return begin()+length;}
 T& operator[](size_t i){return values[i];}const T& operator[](size_t i)const{return values[i];}
 T& front(){return values[0];}const T& front()const{return values[0];}T& back(){return values[length-1];}const T& back()const{return values[length-1];}
 __attribute__((noinline)) bool reserve(size_t n){
  if(n<=space)return true;if(n>SIZE_MAX/sizeof(T)){failed=true;return memoryFailure();}
  auto* next=static_cast<T*>(indexStorage(arena,n*sizeof(T)));if(!next){failed=true;return false;}
  for(size_t i=0;i<length;++i){new(next+i)T(std::move(values[i]));values[i].~T();}
  if(space)indexFree(arena,values);values=next;space=n;return true;
 }
 // Optional read-ahead must not make an otherwise allocation-free read fail.
 bool tryReserve(size_t n){
  if(n<=space)return true;if(n>SIZE_MAX/sizeof(T))return false;
  auto* next=static_cast<T*>(arena?arena->allocate(n*sizeof(T)):std::malloc(n*sizeof(T)));if(!next)return false;
  for(size_t i=0;i<length;++i){new(next+i)T(std::move(values[i]));values[i].~T();}
  if(space)indexFree(arena,values);values=next;space=n;return true;
 }
 bool resize(size_t n){if(!reserve(n))return false;while(length>n)values[--length].~T();while(length<n)new(values+length++)T{};return true;}
 bool assign(size_t n,const T& value){if(!reserve(n))return false;clear();while(length<n)new(values+length++)T(value);return true;}
 bool push_back(T value){if(!grow(length+1))return false;new(values+length++)T(std::move(value));return true;}
 void pop_back(){values[--length].~T();}void clear(){while(length)pop_back();failed=false;}
 iterator erase(const_iterator first,const_iterator last){const auto at=first-begin(),count=last-first;for(size_t i=at;i+count<length;++i)values[i]=std::move(values[i+count]);for(size_t i=0;i<size_t(count);++i)pop_back();return begin()+at;}
 iterator erase(const_iterator p){return erase(p,p+1);}
 iterator insert(const_iterator pos,T value){const auto at=pos-begin();if(!grow(length+1))return end();for(size_t i=length;i>size_t(at);--i){new(values+i)T(std::move(values[i-1]));values[i-1].~T();}new(values+at)T(std::move(value));++length;return begin()+at;}
 template<class It>iterator insert(const_iterator pos,It first,It last){const auto at=pos-begin();const size_t n=last-first;if(!reserve(length+n))return end();for(size_t i=length;i>size_t(at);--i){new(values+i+n-1)T(std::move(values[i-1]));values[i-1].~T();}for(size_t i=0;i<n;++i)new(values+at+i)T(*(first+i));length+=n;return begin()+at;}
 bool operator==(const IndexVector& other)const{return size()==other.size()&&std::equal(begin(),end(),other.begin());}
 bool operator!=(const IndexVector& other)const{return !(*this==other);}
};
class IndexKey {
 static constexpr size_t SMALL=32;
 union KeyStorage {char local[SMALL];char* heap;KeyStorage():local{}{};} storage;
 size_t length=0;ArduinoJson::Allocator* arena=nullptr;
 bool local()const{return length<SMALL;}
 public:
 explicit IndexKey(IndexAllocator<char> a):arena(a.arena){}
 IndexKey(const IndexKey&)=delete;IndexKey& operator=(const IndexKey&)=delete;
 IndexKey(IndexKey&& other)noexcept:length(other.length),arena(other.arena){
  if(local())std::memcpy(storage.local,other.storage.local,SMALL);else storage.heap=other.storage.heap;
  other.length=0;other.storage.local[0]=0;
 }
 ~IndexKey(){if(!local())indexFree(arena,storage.heap);}
 __attribute__((noinline)) bool resize(size_t n){
  const size_t keep=std::min(n,length);const bool wasLocal=local();char* old=wasLocal?nullptr:storage.heap;
  if(n<SMALL){if(old){std::memcpy(storage.local,old,keep);indexFree(arena,old);}storage.local[n]=0;}
  else {auto* next=static_cast<char*>(indexStorage(arena,n+1));if(!next)return false;std::memcpy(next,data(),keep);next[n]=0;storage.heap=next;indexFree(arena,old);}
  length=n;return true;
 }
 char* data(){return local()?storage.local:storage.heap;}const char* data()const{return local()?storage.local:storage.heap;}size_t size()const{return length;}char back()const{return data()[length-1];}
 operator std::string_view()const{return {data(),length};}
 int compare(size_t at,size_t count,std::string_view other)const{return std::string_view(*this).substr(at,count).compare(other);}
};
struct IndexLess {using is_transparent=void;bool operator()(std::string_view a,std::string_view b)const{return a<b;}};
template<class Map,class...Args>typename Map::iterator indexEntry(Map& map,std::string_view name,Args&&...args){
 auto at=map.find(name);if(at!=map.end())return at;
 const auto arena=map.get_allocator().arena;
 typename Map::key_type key{IndexAllocator<char>(arena)};if(!key.resize(name.size()))return map.end();
 std::memcpy(key.data(),name.data(),name.size());
 // The pinned libstdc++ / libc++ node headers fit in eight pointers. The
 // rebound allocator checks the actual request before handing memory to STL.
 IndexNode node(arena,sizeof(typename Map::value_type)+8*sizeof(void*));if(!node.data)return map.end();
 return map.emplace(std::piecewise_construct,std::forward_as_tuple(std::move(key)),std::forward_as_tuple(std::forward<Args>(args)...)).first;
}
} // namespace orbify::bulk
