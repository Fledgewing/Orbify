#!/usr/bin/env python3
"""Build the actual 1010 writer and current reader in distinct namespaces."""
from pathlib import Path
import os,subprocess,sys,tempfile
here=Path(__file__).resolve().parent
up=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 # 1010 and 1025 used this same upstream pin and unchanged writer. Its only
 # BookSync codec patch adds reader checks; no fixture secret is read or logged.
 old=subprocess.check_output(['git','show','HEAD:lib/Serialization/ObfuscationUtils.cpp'],cwd=up,text=True)
 (d/'writer.cpp').write_text(old)
 common=[os.environ.get('CXX','c++'),'-std=c++17','-I'+str(here/'stubs'),'-I'+str(up/'lib/Serialization')]
 subprocess.run(common+['-Dobfuscation=build1010','-c',str(d/'writer.cpp'),'-o',str(d/'writer.o')],check=True)
 flags=['-DWIFI_OCTET_READER'] if 'deobfuscateWifiPasswordFromBase64' in (up/'lib/Serialization/ObfuscationUtils.h').read_text() else []
 subprocess.run(common+flags+[str(here/'Wifi1010Test.cpp'),str(up/'lib/Serialization/ObfuscationUtils.cpp'),str(d/'writer.o'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
