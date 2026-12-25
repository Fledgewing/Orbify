#!/usr/bin/env python3
"""Execute the production boot clock call and HAL getters with independent clocks."""
import argparse
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path


def method(clock, name):
    start = clock.index('bool HalClock::' + name + '(')
    begin = clock.index('{', start)
    depth = 1
    end = begin + 1
    while depth:
        depth += (clock[end] == '{') - (clock[end] == '}')
        end += 1
    return clock[start:end]


def run(checkout):
    clock = (checkout / 'lib/hal/HalClock.cpp').read_text()
    main = (checkout / 'src/main.cpp').read_text()
    methods = method(clock, 'getReadingDateTime')
    if 'bool HalClock::readRtcDateTime(' in clock:
        methods += '\n' + method(clock, 'readRtcDateTime')
    boot_call = re.search(
        r'halClock\.(?:getReadingDateTime|readRtcDateTime)\('
        r'\s*rtcYear,\s*rtcMonth,\s*rtcDay,\s*rtcHour,\s*rtcMinute,\s*rtcSecond\)',
        main,
    )
    assert boot_call is not None, 'RTC boot call missing'
    opening = list(re.finditer(r'\bif\s*\(', main[:boot_call.start()]))[-1].end()
    depth, end = 1, opening
    while depth:
        depth += (main[end] == '(') - (main[end] == ')')
        end += 1
    assert opening <= boot_call.start() < end, 'RTC boot condition missing'
    boot_condition = main[opening:end - 1]
    source = r'''
    #include <cstdint>
    #include <cstdio>
    #include <ctime>
    struct Rtc {
      struct DateTime {uint16_t year; uint8_t month, day, hour, minute, second;};
      bool now(DateTime& out) const;
    };
    Rtc::DateTime liveRtc{2026,12,6,6,54,0};
    bool rtcResponds=true;
    bool Rtc::now(DateTime& out) const {out=liveRtc;return rtcResponds;}
    namespace trustedtime {
    enum class ClockSource {Unknown,Rtc,Retained,Sntp};
    ClockSource source=ClockSource::Retained;
    ClockSource clockStatus(){return source;}
    }
    bool isValidDate(uint16_t y,uint8_t m,uint8_t d){return y==2026 && m==12 && d==6;}
    time_t fakeSystem=1796539740; // 06:49 UTC: plausible retained time, five minutes behind RTC.
    #define time(...) fakeSystem
    struct HalClock {
      bool _available=true;
      Rtc _sdkRtc;
      bool isAvailable()const{return _available;}
      bool getReadingDateTime(uint16_t&,uint8_t&,uint8_t&,uint8_t&,uint8_t&,uint8_t&)const;
      bool readRtcDateTime(uint16_t&,uint8_t&,uint8_t&,uint8_t&,uint8_t&,uint8_t&)const;
    } halClock;
    ''' + methods + r'''
    int main(){
      int failed=0;
      uint16_t rtcYear=0;uint8_t rtcMonth=0,rtcDay=0,rtcHour=0,rtcMinute=0,rtcSecond=0;
      auto bootRead=[&]{return ''' + boot_condition + r''';};
      if(!bootRead() || rtcHour!=6 || rtcMinute!=54){puts("Boot seed lost the live RTC behind a plausible system clock");++failed;}
      halClock._available=false;
      if(bootRead()){puts("A retained system clock must not masquerade as an RTC boot seed");++failed;}
      halClock._available=true;rtcResponds=false;
      if(bootRead()){puts("An unreadable RTC must not supply a boot seed");++failed;}
      rtcResponds=true;fakeSystem=0;trustedtime::source=trustedtime::ClockSource::Unknown;
      if(!bootRead() || rtcMinute!=54){puts("Cold boot lost its RTC seed");++failed;}
      fakeSystem=1796539740;trustedtime::source=trustedtime::ClockSource::Sntp;
      if(!halClock.getReadingDateTime(rtcYear,rtcMonth,rtcDay,rtcHour,rtcMinute,rtcSecond) || rtcMinute!=49){
        puts("Display/calendar readers must keep the proven system clock");++failed;
      }
      halClock._available=false;
      if(!halClock.getReadingDateTime(rtcYear,rtcMonth,rtcDay,rtcHour,rtcMinute,rtcSecond) || rtcMinute!=49){
        puts("Readers without an RTC lost system-clock display");++failed;
      }
      return failed?1:0;
    }
    '''
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / 'clock.cpp').write_text(source)
        subprocess.run([*shlex.split(os.environ.get('CXX', 'c++')), '-std=c++17',
                        str(root / 'clock.cpp'), '-o', str(root / 'clock')], check=True)
        subprocess.run([str(root / 'clock')], check=True)
    print('PASS production RTC boot seed and canonical display sources')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    run(parser.parse_args().checkout)
