#!/usr/bin/env python3
"""Keep the C3 transport loan out of JSON parsing and payloads out of logs."""
import sys
from pathlib import Path
source=(Path(sys.argv[1])/"src/network/BookOrbitCatalogClient.cpp").read_text()
assert "classifyBody" not in source and "char preview[" not in source and "preview=" not in source
assert '"Invalid catalog JSON: %s (http=%d, bytes=%u)"' in source
assert "jsonAllocate(1900)" in source and "wireReply.append" in source
release=source.index("  wireMemory.reset();")
filter_build=source.index("buildFilter(filter)",release)
parse=source.index("orbify::readJsonStream(outDoc, reader",filter_build)
assert release<filter_build<parse
copy=source.index("std::memcpy(decodedMemory.get(),responseMemory,responseSize)")
project=source.index("OrbifyCompression::project",release)
assert copy<release<project<filter_build<parse
assert "orbify::identityCopyFits(responseSize" in source
assert "heap_caps_malloc(responseSize,caps)" in source
assert 'Storage.openFileForWrite("BookOrbit",TMP_PATH,plain)' in source
assert "if(!cached.serve||cached.fetch)cacheRead.unlock();" in source
print("PASS catalog transport: prepaid C3 loan released before JSON, no error payload logging")
