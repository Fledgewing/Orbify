// SPDX-License-Identifier: GPL-3.0-or-later
// The writer object is built separately from the unmodified pinned source used
// by build 1010. Only its namespace is renamed, so this is not a test encoder.
#include <ObfuscationUtils.h>
#include <cstdlib>
#include <iostream>
namespace build1010 {String obfuscateToBase64(const std::string&);}
void check(bool ok,const char* label){if(!ok){std::cerr<<"FAIL: "<<label<<'\n';std::exit(1);}}
int main(){
 using obfuscation::DecodeStatus;
 for(const auto& plain:{std::string("fixture-pass"),std::string("fixture-")+char(0xe9)+char(0xff),std::string("fixture-\tpass"),std::string("fixture\0tail",12)}) {
  const auto saved=build1010::obfuscateToBase64(plain);
  DecodeStatus status=DecodeStatus::INVALID;
#ifdef WIFI_OCTET_READER
  const auto loaded=obfuscation::deobfuscateWifiPasswordFromBase64(saved.c_str(),64,&status);
#else
  const auto loaded=obfuscation::deobfuscateFromBase64(saved.c_str(),64,&status);
#endif
  check(loaded==plain&&status==DecodeStatus::VALIDATED,"1010 Wi-Fi password survives update");
  check(std::string(loaded.c_str())==std::string(plain.c_str()),"same radio C-string prefix");
  check(obfuscation::obfuscateToBase64(loaded)==saved,"no migration or rewrite needed");
 }
 DecodeStatus status;
 const auto binary=build1010::obfuscateToBase64(std::string("fixture-")+char(0xff));
 check(obfuscation::deobfuscateFromBase64(binary.c_str(),64,&status).empty()&&status==DecodeStatus::INVALID,"BookOrbit editor keeps text validation");
#ifdef WIFI_OCTET_READER
 const auto nul=build1010::obfuscateToBase64(std::string("fixture\0tail",12));
 check(obfuscation::deobfuscateWifiPasswordFromBase64(nul.c_str(),64,&status)==std::string("fixture\0tail",12),"validated bytes retain existing C-string semantics");
 check(obfuscation::deobfuscateWifiPasswordFromBase64(binary.c_str(),2,&status).empty()&&status==DecodeStatus::TOO_LONG,"bounded Wi-Fi decoding");
 auto tampered=binary;tampered[tampered.size()/2]^=1;
 check(obfuscation::deobfuscateWifiPasswordFromBase64(tampered.c_str(),64,&status).empty(),"damaged checksum is rejected");
#endif
 std::cout<<"PASS 1010 writer / current reader: Wi-Fi octets preserved, account validation retained (no values logged)\n";
}
