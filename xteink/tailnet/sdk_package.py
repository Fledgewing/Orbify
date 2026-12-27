"""BookSync-owned streamed bulk body buffer in the pinned SDK."""
from pathlib import Path
import json

def patch(root):
    from keyboard_package import patch as patch_keyboard
    patch_keyboard(root)
    refresh_links(root)
    patch_packet_probes(root)
    patch_packet_vectors(root)
    patch_transient_text(root)
    patch_refresh_transport(root)
    patch_private_logs(root)
    patch_refresh_fragment(root)
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    s=p.read_text()
    if "BookSync bulk body buffer" in s:
        patch_bulk_headers(p);patch_reuse_and_pressure(root);patch_header_read_ahead(root);return
    anchor="  void setTimeout(uint32_t ms) { _timeoutMs = ms; }"
    if anchor not in s or s.count("    uint8_t buf[READ_CHUNK];")!=2:
        raise RuntimeError("SDK body-buffer anchors changed")
    s=s.replace(anchor,anchor+"\n  // BookSync bulk body buffer: borrowed for this synchronous request only.\n  void setBodyBuffer(uint8_t* data,size_t size) { _bodyData=data;_bodySize=size; }\n")
    for name,args,call in [("readFixed","Client& c, size_t count, const DataCallback& onData, const AbortCallback& shouldAbort = nullptr","c,count,onData,shouldAbort"),("readUntilClose","Client& c, const DataCallback& onData, const AbortCallback& shouldAbort = nullptr","c,onData,shouldAbort")]:
        old=f"  bool {name}({args}) {{\n    uint8_t buf[READ_CHUNK];"
        baseargs=args.replace(" = nullptr","")
        new=(f"  bool {name}({args}) {{\n"
             f"    if (_bodyData) return {name}Buffer({call},_bodyData,_bodySize);\n"
             f"    return {name}Stack({call});\n  }}\n"
             f"  __attribute__((noinline)) bool {name}Stack({baseargs}) {{\n"
             f"    uint8_t buf[READ_CHUNK];return {name}Buffer({call},buf,sizeof(buf));\n  }}\n"
             f"  bool {name}Buffer({baseargs},uint8_t* buf,size_t capacity) {{")
        if old not in s:raise RuntimeError("SDK streaming reader changed: "+name)
        s=s.replace(old,new)
    s=s.replace("remaining < sizeof(buf) ? remaining : sizeof(buf)","remaining < capacity ? remaining : capacity").replace("c.read(buf, sizeof(buf))","c.read(buf, capacity)")
    s=s.replace("  static constexpr size_t READ_CHUNK = 2048;","  uint8_t* _bodyData=nullptr;\n  size_t _bodySize=0;\n  static constexpr size_t READ_CHUNK = 2048;")
    p.write_text(s)
    patch_bulk_headers(p)
    patch_reuse_and_pressure(root)
    patch_header_read_ahead(root)

def patch_bulk_headers(p):
    s=p.read_text()
    marker="BookSync bulk drains browser-only CSP"
    if marker in s:return
    anchor="        if (skipped) continue;\n        if (line.size() >= MAX_LINE) {"
    if s.count(anchor)!=1:raise RuntimeError("SDK bulk CSP drain anchor changed")
    replacement="""        if (skipped) continue;
        // BookSync bulk drains browser-only CSP without retaining or copying it.
        // Keep counting every wire byte and applying the same absolute deadline.
        if (_bodyData && allowCsp && line.size() == sizeof(CSP_PREFIX)-1 &&
            std::equal(CSP_PREFIX,CSP_PREFIX+sizeof(CSP_PREFIX)-1,line.begin(),
                       [](unsigned char a,unsigned char b){return a==tolower(b);})) {
          skipped=true;line.clear();continue;
        }
        if (line.size() >= MAX_LINE) {"""
    s=s.replace(anchor,replacement)
    p.write_text(s)


def patch_packet_probes(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/src/SecureClient.cpp"
    s=p.read_text()
    if "BookSync network memory phase probes" in s:return
    include='#include "SecureClient.h"'
    connected='  _tcpConnected = true;'
    handshake='  _connected = true;'
    before='  if (!_transport.connect(host, port)) {'
    if any(s.count(anchor)!=1 for anchor in (include,connected,handshake,before)):
        raise RuntimeError("SDK network phase probe anchors changed")
    s=s.replace(include,include+"\n// BookSync network memory phase probes: weak for framework-only library builds.\n"
        'extern "C" void tailnet_packet_probe(const char*) __attribute__((weak));\n')
    s=s.replace(before,'  if (tailnet_packet_probe) tailnet_packet_probe("before TCP");\n'+before)
    s=s.replace(connected,connected+'\n  if (tailnet_packet_probe) tailnet_packet_probe("after TCP");')
    s=s.replace(handshake,handshake+'\n  if (tailnet_packet_probe) tailnet_packet_probe("after TLS");')
    p.write_text(s)


def patch_packet_vectors(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    s=p.read_text()
    if "BookSync external HTTP header tables" in s:
        # All SDK consumers must have one class definition, including host/library
        # builders that do not inherit the project's per-reader preprocessor flags.
        for kind,field in (("Header","_responseHeaders"),("std::string","_headers")):
            old=(f"#if CROSSINK_TAILNET_TLS_PSRAM\n  std::vector<{kind},BookSyncPacketAllocator<{kind}>> {field};\n"
                 f"#else\n  std::vector<{kind}> {field};\n#endif")
            s=s.replace(old,f"std::vector<{kind},BookSyncPacketAllocator<{kind}>> {field};")
        if p.read_text()!=s:p.write_text(s)
        return
    anchor="namespace freeink {"
    if s.count(anchor)!=1 or s.count("std::vector<Header> _responseHeaders;")!=1 or s.count("std::vector<std::string> _headers;")!=1:
        raise RuntimeError("SDK HTTP header table anchors changed")
    allocator='''// BookSync external HTTP header tables: strings/API stay unchanged.
extern "C" void* tailnet_packet_malloc(size_t) __attribute__((weak));
extern "C" void tailnet_packet_free(void*) __attribute__((weak));
namespace freeink {
template<class T> struct BookSyncPacketAllocator {
  using value_type=T;
  BookSyncPacketAllocator()=default;
  template<class U> BookSyncPacketAllocator(const BookSyncPacketAllocator<U>&) {}
  T* allocate(size_t count) {
    if(count>SIZE_MAX/sizeof(T))std::abort();
    void* p=tailnet_packet_malloc?tailnet_packet_malloc(count*sizeof(T)):std::malloc(count*sizeof(T));
    if(!p)std::abort(); // same nonthrowing-firmware OOM contract as std::allocator
    return static_cast<T*>(p);
  }
  void deallocate(T* p,size_t) { if(tailnet_packet_free)tailnet_packet_free(p);else std::free(p); }
};
template<class T,class U> bool operator==(const BookSyncPacketAllocator<T>&,const BookSyncPacketAllocator<U>&){return true;}
template<class T,class U> bool operator!=(const BookSyncPacketAllocator<T>&,const BookSyncPacketAllocator<U>&){return false;}
'''
    s=s.replace(anchor,allocator,1)
    for kind,field in (("Header","_responseHeaders"),("std::string","_headers")):
        original=f"std::vector<{kind}> {field};"
        replacement=f"std::vector<{kind},BookSyncPacketAllocator<{kind}>> {field};"
        s=s.replace(original,replacement)
    p.write_text(s)


def refresh_links(root):
    """PlatformIO symlink specs are relative to the project, even in a copied cache."""
    root=Path(root).resolve()
    for p in (root/".pio/libdeps").glob("*/*.pio-link"):
        data=json.loads(p.read_text())
        if data.get("spec",{}).get("uri","").startswith("symlink://freeink-sdk/") and data.get("cwd")!=str(root):
            data["cwd"]=str(root)
            p.write_text(json.dumps(data))


def patch_transient_text(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    s=p.read_text()
    if "BookSync external transient HTTP text" in s:return
    anchors=("    std::string req;","    std::string().swap(req);",
             "      std::string line;", "Client& c, std::string& line,",
             "        std::string name = line.substr(0, colon);",
             "        std::string value = line.substr(colon + 1);",
             "      const std::string sizeText = ext == std::string::npos ? line : line.substr(0, ext);")
    if any(s.count(a)!=n for a,n in zip(anchors,(1,1,1,2,1,1,1))):
        raise RuntimeError("SDK transient HTTP text anchors changed")
    marker="\n\nclass SecureHttpClient {"
    if s.count(marker)!=1:raise RuntimeError("SDK class anchor changed")
    s=s.replace(marker,"\n// BookSync external transient HTTP text; public strings and framing stay unchanged.\n"
        "using BookSyncPacketString=std::basic_string<char,std::char_traits<char>,BookSyncPacketAllocator<char>>;\n"+marker,1)
    s=s.replace(anchors[0],"    BookSyncPacketString req;")
    s=s.replace(anchors[1],"    BookSyncPacketString().swap(req);")
    s=s.replace(anchors[2],"      BookSyncPacketString line;")
    s=s.replace(anchors[3],"Client& c, BookSyncPacketString& line,")
    s=s.replace(anchors[4],"        std::string name(line.data(), colon);")
    s=s.replace(anchors[5],"        std::string value(line.data()+colon+1, line.size()-colon-1);")
    s=s.replace(anchors[6],"      const std::string sizeText(line.data(), ext == std::string::npos ? line.size() : ext);")
    chunk=s.index("  bool readChunked(")
    at=s.index("    std::string line;",chunk)
    s=s[:at]+s[at:].replace("    std::string line;","    BookSyncPacketString line;",1)
    p.write_text(s)


def patch_refresh_transport(root):
    base=Path(root)/"freeink-sdk/libs/network/SecureNet"
    p=base/"include/SecureHttpClient.h";s=p.read_text()
    if "BookSync bounded refresh transport" not in s:
        marker="namespace freeink {"
        s=s.replace(marker,'// BookSync bounded refresh transport: absent hooks preserve non-refresh behavior.\nextern "C" unsigned booksync_http_budget_ms() __attribute__((weak));\nextern "C" void booksync_http_connected() __attribute__((weak));\nextern "C" void booksync_http_failure(unsigned) __attribute__((weak));\n'+marker,1)
        anchor="for (int attempt = 0; attempt < 2; ++attempt) {"
        if s.count(anchor)!=1:raise RuntimeError("SDK request retry anchor changed")
        s=s.replace(anchor,"for (int attempt = 0; attempt < (booksync_http_budget_ms && booksync_http_budget_ms()?1:2); ++attempt) {")
        s=s.replace("if (connectionMatches()) return true;", "if (connectionMatches()) { if(booksync_http_connected)booksync_http_connected();return true; }")
        s=s.replace("      if (!_secure.connect(_host.c_str(), _port)) {", "      if (!_secure.connect(_host.c_str(), _port)) {\n        if(booksync_http_failure)booksync_http_failure(2);")
        anchor="      if (!hostResolves(_host.c_str()) || !_plain.connect(_host.c_str(), _port)) return false;"
        if s.count(anchor)!=1:raise RuntimeError("SDK plain connect anchor changed")
        s=s.replace(anchor,"      if (!hostResolves(_host.c_str()) || !_plain.connect(_host.c_str(), _port)) { if(booksync_http_failure)booksync_http_failure(3);return false; }")
        s=s.replace("    _connHost = _host;", "    if(booksync_http_connected)booksync_http_connected();\n    _connHost = _host;")
        p.write_text(s)
    if "BookSync separate connect and read budgets" not in s:
        anchor='    closeConnection();\n    if (_scheme == "https") {'
        if s.count(anchor)!=1:raise RuntimeError("SDK connection budget anchor changed")
        s=s.replace(anchor,'    closeConnection();\n    // BookSync separate connect and read budgets: cancellation polls during reads.\n    const uint32_t budget=booksync_http_budget_ms?booksync_http_budget_ms():0;\n    const uint32_t connectTimeout=budget?std::min<uint32_t>(_timeoutMs,budget):_timeoutMs;\n    if (_scheme == "https") {')
        for before,after in [('      _secure.setTimeout(_timeoutMs);','      _secure.setTimeout(connectTimeout);'),('      _plain.setConnectionTimeout(_timeoutMs);','      _plain.setConnectionTimeout(connectTimeout);')]:
            if s.count(before)!=1:raise RuntimeError("SDK connect timeout selector changed")
            s=s.replace(before,after)
        p.write_text(s)
    p=base/"src/SecureClient.cpp";s=p.read_text()
    if "BookSync refresh failure classification" in s:return
    s=s.replace('#include "SecureClient.h"','#include "SecureClient.h"\n// BookSync refresh failure classification; no host or credential data.\nextern "C" void booksync_http_failure(unsigned) __attribute__((weak));',1)
    anchor="  if (!_transport.connect(host, port)) {"
    if s.count(anchor)!=1:raise RuntimeError("SDK TCP failure anchor changed")
    s=s.replace(anchor,anchor+"\n    if(booksync_http_failure)booksync_http_failure(3);",1)
    anchor='  if (Serial) Serial.printf("[SecureNet] DNS lookup failed: %s\\n", host);'
    if s.count(anchor)!=1:raise RuntimeError("SDK DNS failure anchor changed")
    s=s.replace(anchor,"  if(booksync_http_failure)booksync_http_failure(1);\n"+anchor)
    p.write_text(s)


def patch_private_logs(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/src/SecureClient.cpp"
    s=p.read_text()
    s=s.replace('Serial.printf("[SecureClient] TCP connect failed (%s): %s:%u\\n", label, host, port);','Serial.printf("[SecureClient] TCP connect failed (%s)\\n", label);')
    s=s.replace('Serial.printf("[SecureNet] DNS lookup failed: %s\\n", host);','Serial.printf("[SecureNet] DNS lookup failed\\n");')
    if s!=p.read_text():p.write_text(s)





def patch_refresh_fragment(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/src/SecureClient.cpp"
    s=p.read_text()
    if "BookSync refresh MFL" in s:return
    anchor="  _ssl = ssl;"
    if s.count(anchor)!=1:raise RuntimeError("SDK fragment anchor changed")
    s='extern "C" bool booksync_refresh_reserved() __attribute__((weak));\n'+s
    s=s.replace(anchor,anchor+'\n// BookSync refresh MFL: request 2 KiB records; all record storage is prepaid.\n#ifdef HAVE_MAX_FRAGMENT\n  if(booksync_refresh_reserved && booksync_refresh_reserved())wolfSSL_UseMaxFragment(ssl,WOLFSSL_MFL_2_11);\n#endif')
    p.write_text(s)


def patch_reuse_and_pressure(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    s=p.read_text()
    if 'BookSync request header text' not in s:
        field='std::vector<std::string,BookSyncPacketAllocator<std::string>> _headers;'
        line='    std::string line;\n    line.reserve(name.size() + value.size() + 4);'
        if s.count(field)!=1 or s.count(line)!=1 or s.count('for (const std::string& h : _headers)')!=2:
            raise RuntimeError("SDK request header text anchors changed")
        s=s.replace(field,'// BookSync request header text: retained request values are CPU-owned too.\n  std::vector<BookSyncPacketString,BookSyncPacketAllocator<BookSyncPacketString>> _headers;')
        s=s.replace(line,line.replace('std::string','BookSyncPacketString'))
        s=s.replace('line.append(name).append(": ").append(value).append("\\r\\n");','line.append(name.data(),name.size()).append(": ").append(value.data(),value.size()).append("\\r\\n");')
        s=s.replace('for (const std::string& h : _headers)','for (const auto& h : _headers)')
    s=s.replace('for (int attempt = 0; attempt < (booksync_http_budget_ms && booksync_http_budget_ms()?1:2); ++attempt) {','for (int attempt = 0; attempt < 2; ++attempt) {')
    anchor='      if (!readHeaderLine(*_conn, line, headerDeadline, headerBytes, skipped, false, shouldAbort)) {\n        closeConnection();\n        if (reusing && attempt == 0 && !_aborted) continue;'
    replacement=anchor.replace('if (reusing && attempt == 0 && !_aborted)', 'if (reusing && attempt == 0 && headerBytes == 0 && !_aborted)')
    if anchor in s:s=s.replace(anchor,replacement)
    elif replacement not in s:raise RuntimeError("SDK stale-socket header anchor changed")
    if 'BookSync read back-pressure' not in s:
        s='#include <cstdint>\n#include <cstddef>\nextern "C" uint32_t booksync_http_read_wait(size_t) __attribute__((weak));\n'+s
        for anchor in ('      const size_t want = remaining < capacity ? remaining : capacity;', '      const int n = c.read(buf, capacity);'):
            if s.count(anchor)!=1:raise RuntimeError("SDK body pressure anchor changed")
            s=s.replace(anchor,'      // BookSync read back-pressure: keep the live connection and stop draining TCP.\n      if (_bodyData && booksync_http_read_wait) {\n        const uint32_t waited=booksync_http_read_wait(_downloaded);\n        if (waited==UINT32_MAX) return false;\n        deadline+=waited;\n      }\n'+anchor)
    if not s.startswith("#include <cstdint>"):s="#include <cstdint>\n#include <cstddef>\n"+s
    p.write_text(s)


def patch_header_read_ahead(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    s=p.read_text()
    previous="""  // BookSync buffered framing: fixed caller-owned client storage, no per-byte
  // lwIP/wolfSSL calls for large response headers or chunk framing.
  uint8_t _framing[256];size_t _framingAt=0,_framingSize=0;
  int bufferedAvailable(Client& c){return _framingAt<_framingSize?int(_framingSize-_framingAt):c.available();}
  int bufferedByte(Client& c){
    if(_framingAt==_framingSize){
      const int available=c.available();if(available<=0)return -1;
      const int n=c.read(_framing,std::min<size_t>(sizeof(_framing),available));
      if(n<=0)return -1;_framingAt=0;_framingSize=size_t(n);
    }
    return _framing[_framingAt++];
  }
  int bufferedRead(Client& c,uint8_t* buf,size_t capacity){
    if(_framingAt<_framingSize){const auto n=std::min(capacity,_framingSize-_framingAt);memcpy(buf,_framing+_framingAt,n);_framingAt+=n;return int(n);}
    return c.read(buf, capacity);
  }

"""
    helper="""  // BookSync buffered framing: fixed caller-owned client storage, no per-byte
  // lwIP/wolfSSL calls for large response headers or chunk framing.
  // BookSync borrowed framing: reuse the prepaid body buffer, no extra heap.
  uint8_t _framing[256];size_t _framingAt=0,_framingSize=0;
  uint8_t* framingData(){return _bodyData&&_bodySize>=sizeof(_framing)?_bodyData:_framing;}
  size_t framingCapacity(){return _bodyData&&_bodySize>=sizeof(_framing)?std::min<size_t>(_bodySize,2048):sizeof(_framing);}
  int bufferedAvailable(Client& c){return _framingAt<_framingSize?int(_framingSize-_framingAt):c.available();}
  int bufferedByte(Client& c){
    if(_framingAt==_framingSize){
      const int available=c.available();if(available<=0)return -1;
      const int n=c.read(framingData(),std::min<size_t>(framingCapacity(),available));
      if(n<=0)return -1;_framingAt=0;_framingSize=size_t(n);
    }
    return framingData()[_framingAt++];
  }
  int bufferedRead(Client& c,uint8_t* buf,size_t capacity){
    if(_framingAt<_framingSize){const auto n=std::min(capacity,_framingSize-_framingAt);memmove(buf,framingData()+_framingAt,n);_framingAt+=n;return int(n);}
    return c.read(buf, capacity);
  }

"""
    if "BookSync borrowed framing" in s:return
    if "BookSync buffered framing" in s:
        if s.count(previous)!=1:raise RuntimeError("SDK framing upgrade anchor changed")
        p.write_text(s.replace(previous,helper,1));return
    anchor="  void resetResponse() {"
    marker="  // Reads one CRLF-terminated line (CR stripped). Returns false on timeout, a"
    start=s.find("  bool readLine(Client& c,")
    if s.count(anchor)!=1 or s.count(marker)!=1 or start<0:
        raise RuntimeError("SDK framing read-ahead anchors changed")
    # Headers, chunks and bodies share every prefetched byte. memmove handles
    # a body destination aliasing the prepaid buffer that held its header.
    s=s[:start]+s[start:].replace("c.available()","bufferedAvailable(c)").replace("c.read()","bufferedByte(c)").replace("c.read(buf, want)","bufferedRead(c,buf,want)").replace("c.read(buf, capacity)","bufferedRead(c,buf,capacity)")
    s=s.replace(anchor,anchor+"\n    _framingAt=_framingSize=0;",1)
    s=s.replace(marker,helper+marker,1);p.write_text(s)


if __name__ == "__main__":
    import sys
    patch(sys.argv[1])
