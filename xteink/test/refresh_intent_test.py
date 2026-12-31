#!/usr/bin/env python3
"""Compile production refresh dispatch/boot code with input and activity test doubles.

No network or devices. Covers Home/Library x touch/Confirm x short/long,
retained Full state, first sync and repair confirmation, and cancelling the offer.
"""
import argparse
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument('checkout', type=Path)
parser.add_argument('--source-root', type=Path, default=ROOT)
args = parser.parse_args()
up, root = args.checkout, args.source_root
home = (up/'src/activities/home/HomeActivity.cpp').read_text()
catalog = (up/'src/activities/browser/bookorbit/BookOrbitCatalogBrowserActivity.cpp').read_text()
activity = (up/'src/activities/network/BookOrbitHomeRefreshActivity.cpp').read_text()
mirror = (root/'xteink/orbify/Mirror.cpp').read_text()
view = (root/'xteink/orbify/CatalogRefresh.inc').read_text()

def between(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]

# These are the shipped branches, not copies of the intended mappings.
hold = between(home, '  const auto startFullRefresh = [this]', '\n#endif\n  int tapped')
tap = between(home, '    case BookOrbitHomeUi::Action::Refresh:', '    case BookOrbitHomeUi::Action::None:')
control = between(catalog, '  if (event.value == HEADER_CONTROL_REFRESH)', '\n#endif\n  if (!self->listOptionsAvailable())')
touch_dispatch = between(catalog, '    if (mappedInput.hasTouchHardware()) {\n      int x = 0, y = 0;', '    if (refreshTapped != 0)') if 'Keep this contact out of the SDK' in catalog else ''
button = between(catalog, '      if (mappedInput.isPressed(MappedInputManager::Button::Confirm) &&\n          mappedInput.getHeldTime() >= LONG_PRESS_MS)', '      if (backRequested) {')
onenter = between(activity, 'void BookOrbitHomeRefreshActivity::onEnter()', '\nvoid BookOrbitHomeRefreshActivity::connect()')
view_prefix = between(view, 'void BookOrbitCatalogBrowserActivity::refreshView', '  // Joining belongs')
problem = between(mirror, 'std::string normalRefreshProblem()', '\nbool saved()') if 'std::string normalRefreshProblem()' in mirror else 'std::string normalRefreshProblem(){return {};}'
loop_offer = between(activity, '  if (offerFullRefresh)', '\n#endif') if '  if (offerFullRefresh)' in activity else ''

source = r'''
#include <cassert>
#include <cstdlib>
#include <functional>
#include <memory>
#include <string>
#include <utility>
#define CROSSINK_TAILNET_ORBIFY_MIRROR 1
#define LOG_INF(...) ((void)0)
constexpr int STR_ORBIFY_FULL_REFRESH=1,STR_ORBIFY_REFRESHING=2;
constexpr unsigned long HOME_FULL_REFRESH_HOLD_MS=1000,LONG_PRESS_MS=1000;
constexpr int HEADER_CONTROL_REFRESH=1;
constexpr unsigned BOOKORBIT_HOME_REFRESH_PAYLOAD_QUICK=2;
namespace orbify::mirror {constexpr int START_POPUP_MS=1200;}
unsigned long millis(){return 0;}
const char* tr(int){return "refresh";}
void setSilentRestartMessage(const char*){}
int requests=0,restarts=0,quickPayload=0,statuses=0,offers=0,normalRuns=0,resumes=0;
struct ActivityResult {bool isCancelled=false;};
struct ConfirmationActivity {
 template<class... A> ConfirmationActivity(A&&...){++offers;}
 void setOptionLabels(std::string,std::string){}
};
struct Activity {void onEnter(){}};
struct Manager {template<class T>void pushActivity(T){++statuses;}void goHome(){}};
Manager activityManager;
template<class T,class...A>auto makeUniqueNoThrow(A&&... a){return std::make_unique<T>(std::forward<A>(a)...);}
namespace NetworkBootTarget{constexpr int BOOKORBIT_HOME_REFRESH=1;}
void silentRestartToNetwork(int,unsigned payload=0){++restarts;quickPayload=payload;}
struct Rect {int x,y,width,height;};
Rect catalogRefreshControlRect(int){return {0,0,1,1};}
struct MappedInputManager {
 enum class Button{Confirm};bool pressed=false,released=false,touch=false;unsigned long ms=0;
 bool hasTouchHardware(){return true;}
 bool wasScreenTapped(int&,int&,unsigned long& t){t=ms;return released;}
 bool isScreenTouchTapCandidate(int&,int&,unsigned long& t){t=ms;return touch;}
 bool isScreenTouchHeld(int&,int&){return touch;}
 void suppressCurrentTouchContact(){touch=false;}
 bool isPressed(Button){return pressed;}
 bool wasReleased(Button){return released;}
 unsigned long getHeldTime(){return ms;}
};
namespace OrbifyMirror {
 bool hasSaved=true,repair=false,pending=false,running=false,viewFlag=false,startFlag=false;
 struct Snapshot{bool active=false;};
 Snapshot snapshot(){return {pending};}
 bool saved(){return hasSaved;}bool recoveryPending(){return repair;}
 bool requested(){return pending;}bool busy(){return running;}
 bool takeStatusView(){return std::exchange(viewFlag,false);}
 bool takeStartIntent(){return std::exchange(startFlag,false);}
 void request(){++requests;pending=true;viewFlag=true;startFlag=true;}
 void statusViewOpened(){}void resumeRequested(){++resumes;}
 bool requestIncremental(){if(repair){++requests;pending=true;}return true;}
 std::string normalRefreshProblem();
}
''' + 'namespace OrbifyMirror {\n' + problem + '\n}\n' + r'''
struct BookOrbitHomeUi {
 enum class Action {Refresh}; struct Stop{Action action=Action::Refresh;};Stop stop;
 const Stop* stopContaining(int,int){return &stop;}const Stop* selectedStop(){return &stop;}
};
struct BookOrbitHomeRefreshActivity:Activity {
 int renderer=0;MappedInputManager mappedInput;bool statusOnly=false,normalOnly=false,offerFullRefresh=false;
 bool userFullRefresh=false,scanPending=false;unsigned mirrorPopupUntil=0;
 std::function<void(const ActivityResult&)> answer;
 BookOrbitHomeRefreshActivity(int,MappedInputManager,bool status=false):statusOnly(status){}
 BookOrbitHomeRefreshActivity()=default;
 void requestUpdate(){} void connect(){++requests;}
 template<class T,class F>void startActivityForResult(T,F f){answer=f;}
 void onEnter();void offer(){
''' + loop_offer + r'''
 }
};
''' + onenter + r'''
struct Home {
 int renderer=0;MappedInputManager mappedInput;BookOrbitHomeUi ui,*bookOrbitUi=&ui;
 bool bookOrbitFullRefreshHeld=false;
 void hold(){
''' + hold + r'''
 }
 void activate(){switch(BookOrbitHomeUi::Action::Refresh){
''' + tap + r'''
 }}
};
struct Event{int value=HEADER_CONTROL_REFRESH;bool longPress=false;};
struct BookOrbitCatalogBrowserActivity {
 struct Walk {bool active(){return false;}bool finished(){return false;}} mirrorWalk;
 int renderer=0;MappedInputManager mappedInput;int navLevel=0;int refreshTapped=0;bool longPressFired=false;
 std::function<void(const ActivityResult&)> answer;
 template<class T,class F>void startActivityForResult(T,F f){answer=f;}
 void control(Event event){auto* self=this;
''' + control + r'''
 }
 void button(){
''' + button + r'''
 }
 void touch(){
''' + touch_dispatch + r'''
 }
 void refreshView(bool full);
};
''' + view_prefix + r'''
 ++normalRuns;
}
void reset(){requests=restarts=statuses=offers=normalRuns=quickPayload=resumes=0;
 using namespace OrbifyMirror;hasSaved=true;repair=pending=running=viewFlag=startFlag=false;}
int main(int argc,char** argv){
 const int selected=argc>1?std::atoi(argv[1]):-1;
 for(bool touch:{false,true})for(unsigned duration:{100u,600u,999u,1000u,1200u}){
  const bool full=duration>=1000;
  if(selected>=0 && selected!=int(touch)*2+int(full))continue;
  // Home: execute actual hold handling, then a release/tile activation when not consumed.
  reset();Home h;h.mappedInput.ms=duration;h.mappedInput.touch=touch;h.mappedInput.pressed=!touch;
  h.hold();if(!h.bookOrbitFullRefreshHeld)h.activate();
  assert(restarts==1);assert(full?requests==1:requests==0);

  // Reboot must honor that intent despite an old retained request/status/start marker.
  if(!full){OrbifyMirror::pending=true;OrbifyMirror::viewFlag=true;OrbifyMirror::startFlag=true;}
  BookOrbitHomeRefreshActivity boot;boot.normalOnly=quickPayload==BOOKORBIT_HOME_REFRESH_PAYLOAD_QUICK;
  boot.onEnter();assert(boot.userFullRefresh==full);assert(full?resumes==1:resumes==0);
  // Library: real touch callback or focused Confirm branches.
  reset();BookOrbitCatalogBrowserActivity c;
  if(touch){c.control({HEADER_CONTROL_REFRESH,full});c.refreshView(c.refreshTapped==2);}
  else{c.mappedInput.pressed=full;c.mappedInput.released=!full;c.mappedInput.ms=duration;c.button();}
  assert(full?requests==1:normalRuns==1);assert(offers==0);
 }
 if(selected<0)for(bool active:{false,true})for(bool touch:{false,true}){
  reset();OrbifyMirror::pending=true;OrbifyMirror::running=active;
  Home h;h.mappedInput.ms=1200;h.mappedInput.touch=touch;h.mappedInput.pressed=!touch;h.hold();
  assert(statuses==1 && restarts==0 && requests==0 && resumes==!active);
  reset();OrbifyMirror::pending=true;OrbifyMirror::running=active;
  BookOrbitCatalogBrowserActivity c;c.refreshView(true);
  assert(statuses==1 && restarts==0 && requests==0 && resumes==!active);
 }
 if(selected<0)for(unsigned duration:{100u,600u,999u,1000u,1200u}){
  reset();BookOrbitCatalogBrowserActivity c;c.mappedInput.touch=true;c.mappedInput.ms=duration;
  c.touch();
  if(duration<1000){assert(normalRuns==0 && requests==0);c.mappedInput.touch=false;c.mappedInput.released=true;c.touch();}
  assert(duration<1000?normalRuns==1:requests==1);
 }
 if(selected<0)for(bool repair:{false,true})for(bool cancel:{false,true}){
  reset();OrbifyMirror::hasSaved=false;OrbifyMirror::repair=repair;
  BookOrbitHomeRefreshActivity boot;boot.normalOnly=true;boot.onEnter();
  assert(!boot.userFullRefresh);assert(boot.offerFullRefresh);assert(requests==0);
  boot.offer();assert(offers==1);assert(requests==0);boot.answer({cancel});
  assert(cancel?requests==0:requests>0);
  reset();OrbifyMirror::hasSaved=false;OrbifyMirror::repair=repair;
  BookOrbitCatalogBrowserActivity c;c.refreshView(false);assert(offers==1);assert(requests==0);
  c.answer({cancel});assert(cancel?requests==0:requests==1);
 }
}
'''
with tempfile.TemporaryDirectory() as directory:
    d=Path(directory);(d/'test.cpp').write_text(source)
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-Wall','-Wextra',str(d/'test.cpp'),'-o',str(d/'test')],check=True)
    failures = []
    for case in range(4):
        result = subprocess.run([str(d/'test'), str(case)], capture_output=True)
        label = ('touch' if case // 2 else 'Confirm') + (' long' if case % 2 else ' short')
        print(('PASS ' if result.returncode == 0 else 'FAIL ') + 'Home/Library ' + label)
        if result.returncode: failures.append(label)
    assert not failures, 'production refresh dispatch failed: ' + ', '.join(failures)
    subprocess.run([str(d/'test')],check=True)
# No normal-refresh code may enqueue recovery behind the reader's choice.
assert 'requestIncremental()' not in between(activity, 'void BookOrbitHomeRefreshActivity::onEnter()', '\nvoid BookOrbitHomeRefreshActivity::connect()')
assert 'requestIncremental()' not in between(activity, 'void BookOrbitHomeRefreshActivity::runRefresh()', '\nvoid BookOrbitHomeRefreshActivity::finishRefresh')
assert 'requestIncremental()' not in between(mirror, 'void refreshChanged', '\nbool saved()')
assert 'requestIncremental()' not in between(mirror, 'void Walk::step()', '\nstd::string savedLine()')
assert 'OrbifyMirror::refreshChanged(stop)' in (root/'xteink/orbify/HomeRefresh.cpp').read_text()
print('PASS Home/Library touch/Confirm short/long; retained Full intent; first sync/repair offer and Back; bounded changed-books Home worker')
