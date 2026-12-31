// SPDX-License-Identifier: GPL-3.0-or-later
#include "BufferedSink.h"
#include "TestSupport.h"
struct Destination {
  std::string bytes;size_t calls=0;bool fail=false;
  size_t write(const uint8_t* data,size_t length){++calls;if(fail)return length-1;bytes.append(reinterpret_cast<const char*>(data),length);return length;}
};
int main(){
 uint8_t scratch[4096];Destination file;orbify::bulk::BufferedSink<Destination> out(file,scratch,sizeof(scratch));
 const std::string expected(10300,'x');
 for(unsigned char byte:expected)CHECK(out.write(byte)==1);
 CHECK(out.flush());CHECK(file.bytes==expected);CHECK(file.calls==3);
 Destination broken;broken.fail=true;orbify::bulk::BufferedSink<Destination> bad(broken,scratch,sizeof(scratch));
 CHECK(bad.write(reinterpret_cast<const uint8_t*>(expected.data()),expected.size())==0);
 CHECK(!bad.flush());CHECK(broken.calls==1);CHECK(bad.write(uint8_t('x'))==0);
 orbify::bulk::BufferedSink<Destination> invalid(file,nullptr,0);CHECK(!invalid.flush());CHECK(invalid.write(uint8_t('x'))==0);
 return report("buffered manifest output");
}
