"""BookSync-owned streamed bulk body buffer in the pinned SDK."""
from pathlib import Path

def patch(root):
    p=Path(root)/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    s=p.read_text()
    if "BookSync bulk body buffer" in s:
        patch_bulk_headers(p);return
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
