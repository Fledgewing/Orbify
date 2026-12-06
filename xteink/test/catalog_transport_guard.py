#!/usr/bin/env python3
"""Keep the C3 transport loan out of JSON parsing and payloads out of logs."""
import sys
from pathlib import Path
source=(Path(sys.argv[1])/"src/network/BookOrbitCatalogClient.cpp").read_text()
assert "classifyBody" not in source and "char preview[" not in source and "preview=" not in source
assert '"Invalid catalog JSON: %s (http=%d, bytes=%u)"' in source
assert "jsonAllocate(1900)" in source and "wireReply.append" in source
release=source.index("  wireMemory.reset();")
filter_build=source.index("  buildFilter(filter);",release)
parse=source.index("deserializeJson(outDoc, reader",filter_build)
assert release<filter_build<parse
assert "Identity replies use SD before the loan returns" in source
print("PASS catalog transport: prepaid C3 loan released before JSON, no error payload logging")
