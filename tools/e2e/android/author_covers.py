#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Grouped cover/cache acceptance on an explicitly selected M8C-sized emulator.

Run setup and home.seed first. Uses the neutral fake server adapter and production
publication/renderer. Captures author/series and their cached second-page first paint.
"""
import argparse
import json
from pathlib import Path
import time
from run import Emulator


def review(d, out):
    out.mkdir(parents=True, exist_ok=True)
    assert d.shell("wm", "size").splitlines()[-1].endswith("1404x1872")
    assert d.shell("wm", "density").splitlines()[-1].endswith(": 300")
    d.wait_companion()
    d.dismiss_color_notice()
    # Reuse an already prepared fixture account/host. Reopening Account and
    # replacing Home invalidates unrelated cached windows and queues Home work
    # ahead of this grouped-navigation scenario.
    d.command('Library.companion.setupLater();Library.settings.write("news_012_pending",false);if not HomeHost.active then HomeHost.show() end;return true')
    signed_in=d.command('local p=Library.paint("account");local a=p:accountState();p:flush(true);return a.signedIn and "yes" or "no"')=="yes"
    if not signed_in:
        d.command('AccountView.open();AccountView.active:command("account.signIn",{server="https://fixture.example.test",username="reader",password="fixture"});return true')
        d.wait_projection()
        d.command('assert(AccountView.active.state.signedIn);AccountView.active:close();return true')
        d.wait_projection()
    checks=[]
    for group in ("author", "series"):
        d.command('HomeHost.active:showList("Library","all",{group="'+group+'"});return true')
        d.wait_projection()
        d.command('local h=HomeHost.active;assert(h.list_result.total==59);assert(h.list_result.group_limit==5);assert(#h.list_result.items==math.min(5,h.list_result.group_total-(h.list_result.offset or 0)));assert(h.metrics.rows<=32);for _,r in ipairs(h.list_result.items) do for _,b in ipairs(r.books) do assert(b.cover_path and b.cover_path:find("local%-covers"),"group missed the shared extracted cover cache") end end;return true')
        pages=int(d.command('return math.ceil(HomeHost.active.list_result.group_total/5)'))
        has_next=d.command('return HomeHost.active.list_result.next and "yes" or "no"')=="yes"
        # The stock fixture has four series groups, all fitting on one page.
        if not has_next:
            assert group=="series", "author fixture must exercise cached paging"
            d.command('UI:forceRePaint();return true')
            d.shot(out/(group+".png"))
            checks.append({"group":group,"shared_cover_cache":True,"single_page":True})
            continue
        # Wait on the exact adjacent saved window through the interface, without
        # navigating or repainting it. First navigation below must already be ready.
        deadline=time.monotonic()+20
        while d.command('local h=HomeHost.active;local s=h.list_layout.pages[1].placements[1].settings;local p=Library.paint("library");p:capabilities();local g=SeriesPlan.groupGeometry(h.dimen.w,h.dimen.h,CatalogUI.kit().px);local r=p:groups(s.source,s.query,h.list_result.next,24,s.exclude_current,g.covers,g.groups);p:flush(true);return r.pending and "pending" or "ready"') != "ready":
            if time.monotonic()>deadline: raise TimeoutError(group+" adjacent window not saved")
            time.sleep(.2)
        d.command('UI:forceRePaint();return true')
        d.shot(out/(group+".png"))
        d.command('HomeHost.active:listPage(1);local h=HomeHost.active;assert(not h.list_result.pending,"cached page flashed Loading");assert(h.list_result.total==59,"cached page flashed Counting");assert(#h.list_result.items==math.min(5,h.list_result.group_total-h.list_result.offset));return true')
        d.shot(out/(group+"-page-2-first-paint.png"))
        d.command('HomeHost.active:listPage(-1);assert(not HomeHost.active.list_result.pending);return true')
        checks.append({"group":group,"shared_cover_cache":True,"cached_next_first_paint":True,"cached_back_first_paint":True,"groups_per_page":5,"pages":pages})
    (out/"checks.json").write_text(json.dumps(checks,indent=2)+"\n")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--serial",required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    review(Emulator(a.serial),a.out)
