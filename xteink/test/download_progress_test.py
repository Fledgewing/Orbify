#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile shipped download presentation, HTTP notifier and cancellation polling."""
from pathlib import Path
import os, subprocess, sys, tempfile
root=Path(__file__).resolve().parents[2]
up=Path(sys.argv[1])
source=(up/'src/activities/browser/bookorbit/BookOrbitCatalogBrowserActivity.cpp').read_text()
http=(up/'src/network/HttpDownloader.cpp').read_text()
frame=source[source.index('void BookOrbitCatalogBrowserActivity::render(RenderLock&&)'):source.index('  const bool listOptionsShown',source.index('void BookOrbitCatalogBrowserActivity::render(RenderLock&&)'))]+'  renderDownload(pageWidth, pageHeight);\n}\n'
notifier=http[http.index('class ProgressNotifier {'):http.index('// Throughput of one file download')]
poll=source[source.index('  bool cancelRequested = false;',source.index('void BookOrbitCatalogBrowserActivity::transferBook')):source.index('  // A replacement a reset interrupted:')]
# Integration guards supplement execution of the shipped methods below.
assert 'showDownloadScreen(title); // connectForMiss()' in source
assert 'onDownloadProgress(downloaded, total);' in source
assert http.index('writer.finish(checkpoint)') < http.index('sink.resumeOffset = sink.downloaded;')
assert http.index('writer.finish(checkpoint)') < http.index('options.validate(writePath)')
program=r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <string>
#include <vector>
bool parkedBoot=false;bool tailnet_boot_parks(){return parkedBoot;}
unsigned long clockMs=0;unsigned long millis(){return clockMs;}
constexpr unsigned PROGRESS_UPDATE_BYTES=64*1024,PROGRESS_UPDATE_MS=1000;
namespace HttpDownloader {using ProgressCallback=std::function<void(size_t,size_t)>;}
''' + notifier + r'''
constexpr int DOWNLOAD_PROGRESS_STEP_PERCENT=5;
constexpr unsigned DOWNLOAD_PROGRESS_MIN_UPDATE_MS=1000,DOWNLOAD_PROGRESS_MAX_UPDATE_MS=5000;
constexpr int UI_10_FONT_ID=1,STR_DOWNLOADING=2,STR_CONNECTING=3,STR_CANCEL=4;
const char* tr(int id){return id==STR_DOWNLOADING?"Downloading":id==STR_CONNECTING?"Connecting...":"Cancel";}
struct Rect{int x,y,width,height;};
struct GfxRenderer {
 std::vector<std::string> text;std::vector<Rect> windows,fills;int full=0,clears=0;
 int getScreenWidth()const{return 480;}int getScreenHeight()const{return 800;}
 std::string truncatedText(int,const char* s,int){return s;}
 void drawCenteredText(int,int,const char* s){text.emplace_back(s);}
 void drawRect(int,int,int,int){}
 void clearScreen(){++clears;}void fillRect(int x,int y,int w,int h,bool){fills.push_back({x,y,w,h});}
 void displayWindow(int x,int y,int w,int h){windows.push_back({x,y,w,h});}
 void displayBuffer(){++full;}
};
struct MappedInputManager {
 enum class Button{Back};bool home=false,pressed=false,was=false,released=false,header=false,touch=false,cancel=false;int polls=0;
 void update(){++polls;}bool wasHomeGesture(){return home;}
 bool isPressed(Button){return pressed;}bool wasPressed(Button){return was;}bool wasReleased(Button){return released;}
 bool hasTouchHardware(){return touch;}bool wasTapInRect(int,int,int,int){return cancel;}
 struct Labels{const char* btn1;const char* btn2;const char* btn3;const char* btn4;};
 Labels mapLabels(const char* a,const char* b,const char* c,const char* d){return {a,b,c,d};}
};
namespace TouchHeaderBackButton {
 Rect compactHeaderRect(const GfxRenderer&){return {0,0,480,60};}
 bool wasTapped(MappedInputManager& input,Rect){return input.header;}
}
struct Gui {void drawProgressBar(GfxRenderer&,Rect,size_t,size_t){}void drawButtonHints(GfxRenderer&,const char*,const char*,const char*,const char*){}}GUI;
struct BookOrbitCatalogBrowserActivity {
 enum class BrowserState{LOADING,DOWNLOADING};BrowserState state=BrowserState::LOADING;
 GfxRenderer renderer;MappedInputManager mappedInput;std::string statusMessage;
 size_t downloadProgress=0,downloadTotal=0;int downloadLastPercent=-1;unsigned long downloadLastUpdateMs=0;
 bool downloadFramePainted=false,goHomeAfterCancel=false,busyStatusOnly=false;int paints=0;
 struct RenderLock {RenderLock(BookOrbitCatalogBrowserActivity&) {}};
 void requestUpdateAndWait(){render(RenderLock(*this));++paints;}
 void requestUpdate(bool){render(RenderLock(*this));++paints;}
 void render(RenderLock&&);
 void showDownloadScreen(const std::string&);void onDownloadProgress(size_t,size_t);void renderDownload(int,int);
 bool pollInput();
};
#include "CatalogDownload.inc"
''' + frame + r'''
bool BookOrbitCatalogBrowserActivity::pollInput(){
''' + poll + r'''
 return pollCancel();
}
int main(){
 BookOrbitCatalogBrowserActivity browser;
 browser.showDownloadScreen("Fixture book");
 assert(browser.state==BookOrbitCatalogBrowserActivity::BrowserState::DOWNLOADING);
 assert(browser.renderer.text[0]=="Connecting...");
 assert(browser.renderer.windows.back().height==800);
 HttpDownloader::ProgressCallback callback=[&](size_t done,size_t total){browser.onDownloadProgress(done,total);};
 ProgressNotifier progress(callback);progress.setTotal(1024*1024);
 // Reproduce connectForMiss replacing the first download screen with LOADING.
 browser.state=BookOrbitCatalogBrowserActivity::BrowserState::LOADING;
 browser.renderer.text.clear();clockMs=1;progress.notify(1024,false);
 assert(browser.state==BookOrbitCatalogBrowserActivity::BrowserState::DOWNLOADING);
 assert(browser.renderer.text[0]=="Downloading");
 assert(browser.renderer.text[2]=="0%  0.0 / 1.0 MB");
 assert(browser.renderer.windows.back().height==140&&browser.renderer.full==0);
 assert(browser.renderer.clears==1&&browser.renderer.fills.back().height==140);
 clockMs=1001;progress.notify(524288,false);
 assert(browser.renderer.text.back()=="50%  0.5 / 1.0 MB");
 // Less than the paint interval: the bytes advance without another waveform.
 int paints=browser.paints;clockMs=1002;progress.notify(600000,false);assert(browser.paints==paints);
 clockMs=6001;progress.notify(600001,false);assert(browser.paints>paints);
 clockMs=6002;progress.notify(1024*1024,true);assert(browser.renderer.text.back()=="100%  1.0 / 1.0 MB");
 // No Content-Length: leave Connecting on the very first body fragment too.
 browser.showDownloadScreen("Unknown length");ProgressNotifier unknown(callback);
 unknown.notify(17,false);assert(browser.downloadProgress==17&&browser.renderer.text.back()=="0.0 MB");
 assert(!browser.pollInput());
 browser.mappedInput.pressed=true;assert(browser.pollInput());browser.mappedInput.pressed=false;
 browser.mappedInput.released=true;assert(browser.pollInput());browser.mappedInput.released=false;
 browser.mappedInput.header=true;assert(browser.pollInput());browser.mappedInput.header=false;
 browser.mappedInput.touch=true;browser.mappedInput.cancel=true;assert(browser.pollInput());browser.mappedInput.cancel=false;
 browser.mappedInput.home=true;assert(browser.pollInput()&&browser.goHomeAfterCancel);
 assert(browser.mappedInput.polls==6);
 parkedBoot=true;browser.showDownloadScreen("Parked C3");assert(browser.renderer.text.back()=="Cancel");
 assert(browser.renderer.text[browser.renderer.text.size()-3]=="Downloading");
 puts("PASS download: first bytes leave Connecting, percent/MB, bounded partial paints, unknown total, Back/touch Cancel/Home polling");
}
'''
with tempfile.TemporaryDirectory() as directory:
 path=Path(directory);(path/'test.cpp').write_text(program)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-Wall','-Wextra','-I'+str(root/'xteink/orbify'),str(path/'test.cpp'),'-o',str(path/'test')],check=True)
 subprocess.run([str(path/'test')],check=True)
