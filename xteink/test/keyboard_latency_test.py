#!/usr/bin/env python3
"""Compile production SDK input/router and paint paths; no device or network."""
import argparse
import os
import re
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('checkout', type=Path)
parser.add_argument('--case', choices=('timing', 'paint'), required=True)
a = parser.parse_args()
root = a.checkout.resolve()
sdk = root / 'freeink-sdk/libs'
ui = sdk / 'ui/FreeInkUI'
input_lib = sdk / 'hardware/InputManager'
keyboard = (root / 'src/activities/util/KeyboardEntryActivity.cpp').read_text()

common = r'''
#include <cassert>
#include <cstring>
#include <FreeInkUI.h>
using namespace freeink::ui;
namespace fui = freeink::ui;
'''
if a.case == 'timing':
    # Use the activity's production choice of router clock, not a test-side fix.
    clock = re.search(r'inContact, (.+)\);', keyboard).group(1)
    code = common + r'''
#include <InputManager.h>
#include <Wire.h>
void contact(InputManager& input, uint32_t at, bool down) {
  fakeNow = at;
  Wire.mem[0x8150] = 0;
  Wire.mem[0x8151] = 100; Wire.mem[0x8152] = 0;
  Wire.mem[0x8153] = 100; Wire.mem[0x8154] = 0;
  Wire.report(down ? 0x81 : 0x80);
  input.update();
}
int main() {
  Wire.loadFactory(1);
  InputManager input;
  input.begin();
  const uint32_t start = fakeNow + 100;
  InteractionBuffer<4> hits;
  hits.addInteraction({Rect{0,0,200,200}, 1, 'a', uint16_t(InputTouch | InputLongPress), StateNormal});
  TouchHoldRouter router;
  float x=0, y=0; unsigned long touchHeldMs=0;
  contact(input, start, true);
  assert(input.isTouchTapCandidate(x,y,touchHeldMs));
  auto tick = [&] {
    bool candidate=input.isTouchTapCandidate(x,y,touchHeldMs);
    return router.update(hits,candidate,100,100,false,0,0,candidate,''' + clock + r''');
  };
  tick();
  // The main task has sampled down, then presentation blocks dispatch for
  // 660ms. No new contact sample exists: time spent painting is not a hold.
  fakeNow = start + 660;
  auto delayed = tick();
  assert(!delayed.event && "a cached down aged into a long press while painting");
  assert(touchHeldMs == 0);
  contact(input, start+680, false);
  assert(input.wasTouchTap(x,y));
  auto tap = router.update(hits,false,0,0,true,100,100,false,0);
  assert(tap.event && !tap.event.longPress && tap.event.value=='a');
  assert(input.lastTouchHeldMs() == 0 && "unobserved release gap counted as held");
  // Real holds need successive down samples spanning the threshold.
  contact(input,start+800,true); tick();
  bool held = false;
  for (unsigned at=start+804; at<=start+1200; at+=4) {
    contact(input,at,true);
    if (auto event=tick().event) { assert(event.longPress); held=true; }
  }
  assert(held);
  contact(input,start+1220,false);
  assert(!router.update(hits,false,0,0,true,100,100,false,0).event);
  // A dropped/no-ready controller report is not evidence of a continuing hold.
  contact(input,start+1400,true); tick();
  Wire.busDead=true;
  fakeNow=start+2100; input.update();
  assert(!tick().event);
  Wire.busDead=false;
  // GT911 stationary holds stop issuing data-ready frames; successful status
  // polling still confirms the latched contact and must permit a real hold.
  fakeNow=start+2120; input.update();
  assert(!tick().event && "a late status read counted an unobserved gap as contact");
  assert(!input.wasTouchLongPress(x,y));
  bool stationary = false;
  for (unsigned at=start+2124; at<=start+2520; at+=4) {
    fakeNow=at; input.update();
    if (auto event=tick().event) { assert(event.longPress); stationary=true; }
  }
  assert(stationary);
  contact(input,start+2540,false);
  router.update(hits,false,0,0,true,100,100,false,0);
  // First dispatch may itself be late: an observed real hold must not start
  // another 350ms timer at dispatch time.
  contact(input,start+2600,true);
  for (unsigned at=start+2604; at<=start+3000; at+=4) contact(input,at,true);
  auto lateHold=tick();assert(lateHold.event && lateHold.event.longPress);
  contact(input,start+3020,false);
  router.update(hits,false,0,0,true,100,100,false,0);
  // A fresh down report after a polling gap also proves contact only now.
  contact(input,start+3100,true); tick();
  contact(input,start+3760,true);
  assert(!tick().event);
  assert(touchHeldMs == 8 && !input.wasTouchLongPress(x,y));
}
'''
    host = input_lib / 'test/host'
    flags = ['-Wno-unused-parameter', '-DFREEINK_DEVICE_X4PRO=1', '-DARDUINO_USB_CDC_ON_BOOT=1',
             '-DFREEINK_GT911_INT_WAKE=0', '-I'+str(host/'gt911_stubs'), '-I'+str(host/'picco_stubs'),
             '-I'+str(input_lib/'include'), '-I'+str(sdk/'hardware/BoardConfig/include')]
    sources = [input_lib/'src/InputManager.cpp']
else:
    target_source = (ui/'test/host/test_freeinkui.cpp').read_text()
    target = target_source[target_source.index('class FakeDrawTarget'):target_source.index('DeviceContext makeDevice')]
    # Execute the real presentation branch. Old firmware has no window path.
    if 'if (firstPaint) renderer.displayBuffer(HalDisplay::FAST_REFRESH);' in keyboard:
        begin = keyboard.index('  if (firstPaint) renderer.displayBuffer(HalDisplay::FAST_REFRESH);')
        end = keyboard.index('  painted = true;', begin)
        present = keyboard[begin:end]
    else:
        present = 'renderer.displayBuffer();'
    if '  props.paintKey = []' in keyboard:
        start = keyboard.index('  props.paintKey = []')
        end = keyboard.index('\n  };', start) + len('\n  };')
        paint_filter = keyboard[start:end]
    else:
        paint_filter = 'props.paintKey=[](int16_t,Rect,void*) {return true;};'
    code = common + '#include <cstdio>\n#include <FreeInkUIDisplayTarget.h>\n' + target + r'''
struct HalDisplay { enum {FAST_REFRESH}; };
struct Renderer {
  int full=0, partial=0;
  void displayBuffer(int=0) {++full;}
  void displayWindow(int x,int y,int w,int h) {
    assert(x==0 && y==150 && w==480 && h==400); ++partial;
  }
} renderer;
void present(bool firstPaint) {
  struct {int left=0,top=150,right=480,bottom=550;} dirty;
''' + present + r'''
  (void)firstPaint; (void)dirty;
}
// Old SDK compiles too, so the baseline fails a behavioral paint assertion.
struct KeyPaint {bool all; int16_t oldKey,newKey; int left,top,right,bottom;};
KeyPaint dirty{false,'a','b',0,150,480,400};
template<class P> auto filter(P& props,int) -> decltype(props.paintKey,void()) {
  props.paintContext=&dirty;
''' + paint_filter + r'''
}
template<class P> void filter(P&,long) {}
int main() {
  FakeDrawTarget target; DeviceContext device; device.width=480;device.height=800;
  InputSnapshot input; InteractionBuffer<8> interactions;
  KeyboardKey keys[]={{"a","a",KeyKind::Normal,StateNormal,'a',2,true,nullptr},
                      {"b","b",KeyKind::Normal,StateNormal,'b',2,true,nullptr},
                      {"c","c",KeyKind::Normal,StateNormal,'c',2,true,nullptr}};
  KeyboardRow row{keys,3,0}; KeyboardLayout layout{&row,1};
  KeyboardProps props;props.layout=&layout;props.keyAction=1;props.background=Paint::none();
  filter(props,0);
  Frame<8> frame(target,device,input,interactions);
  keyboard(frame,Rect{0,400,480,60},props);
  assert(interactions.count()==3 && "partial painting lost unpainted key targets");
  assert(target.countKind(FakeDrawTarget::Op::Text)==2 && "unchanged keys were repainted");
  present(false);assert(renderer.full==0 && renderer.partial==1);
  present(true);assert(renderer.full==1 && renderer.partial==1);
}
'''
    flags, sources = [], []

with tempfile.TemporaryDirectory(prefix='keyboard-latency-') as directory:
    path = Path(directory)
    (path/'test.cpp').write_text(code)
    subprocess.run([os.environ.get('CXX','c++'), '-std=c++17', '-Wall', '-Wextra', '-Werror',
                    '-I'+str(ui/'include'), *flags, str(path/'test.cpp'),
                    str(ui/'src/FreeInkUI.cpp'), *map(str,sources), '-o', str(path/'test')], check=True)
    subprocess.run([str(path/'test')], check=True)
print('PASS keyboard latency: '+a.case)
