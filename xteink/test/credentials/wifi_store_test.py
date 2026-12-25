#!/usr/bin/env python3
"""Actual Wi-Fi JSON load/save methods, no filesystem or radio implementation."""
from pathlib import Path
import os,subprocess,sys,tempfile
here=Path(__file__).resolve().parent;up=Path(sys.argv[1]).resolve()
source=(up/'src/WifiCredentialStore.cpp').read_text()
start=source.index('void WifiCredentialStore::toJson(')
end=source.index('bool WifiCredentialStore::loadFromFile(',start)
ajson=next((up/'.pio/libdeps').glob('*/ArduinoJson/src'))
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 (d/'store.cpp').write_text('#include <WifiCredentialStore.h>\n#include <ObfuscationUtils.h>\n#include <Logging.h>\n#include <algorithm>\n#include <cstring>\n#include <utility>\n'+source[start:end])
 (d/'test.cpp').write_text(r'''
#include <WifiCredentialStore.h>
#include <ObfuscationUtils.h>
#include <cstdlib>
#include <iostream>
void check(bool ok,const char* label){if(!ok){std::cerr<<"FAIL: "<<label<<'\n';std::exit(1);}}
int main(){
 auto& store=WifiCredentialStore::getInstance();
 JsonDocument input;auto profiles=input["credentials"].to<JsonArray>();
 auto bad=profiles.add<JsonObject>();bad["ssid"]="fixture-unreadable";bad["password_obf"]="not-base64!";
 auto good=profiles.add<JsonObject>();good["ssid"]="fixture-valid";good["password_obf"]=obfuscation::obfuscateToBase64("fixture-pass");
 for(unsigned cycle=0;cycle<3;++cycle){
  check(store.fromJson(input.as<JsonVariantConst>()),"load saved Wi-Fi profiles");
  JsonDocument output;store.toJson(output);
  auto saved=output["credentials"].as<JsonArrayConst>();
  check(saved.size()==2,"ordinary save retains unreadable profile");
  check(std::string(saved[0]["password_obf"].as<const char*>())=="not-base64!","unreadable record preserved byte for byte");
  bool ok=false;auto plain=obfuscation::deobfuscateFromBase64(saved[1]["password_obf"]|"",&ok);
  check(ok&&plain=="fixture-pass","usable saved profile survives");input=output;
 }
 std::cout<<"PASS Wi-Fi JSON: unreadable record retained across three load/save cycles; valid profile preserved (no values logged)\n";
}
''')
 common=[os.environ.get('CXX','c++'),'-std=c++17','-I'+str(here/'stubs'),'-I'+str(ajson),'-I'+str(up/'src'),'-I'+str(up/'lib/Serialization')]
 subprocess.run(common+[str(d/'test.cpp'),str(d/'store.cpp'),str(up/'lib/Serialization/ObfuscationUtils.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
