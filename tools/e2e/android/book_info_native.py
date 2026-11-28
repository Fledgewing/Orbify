#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Book info from an open, signed-out, unindexed EPUB and native statistics DB."""
import argparse
from pathlib import Path
import html
import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import time
import zipfile
from PIL import Image, ImageDraw, ImageFont
sys.dont_write_bytecode=True
from run import Emulator, ROOT, PACKAGE

BOOK='/storage/emulated/0/Documents/NITS-Unindexed.epub'
DESCRIPTION='A notebook found beside the orchard. A reader follows its handwritten clues & discovers why each ordinary day deserves to be remembered.'


def review(d,out):
    out.mkdir(parents=True,exist_ok=True)
    def wait(code):
        deadline=time.monotonic()+30
        while d.command(code)!='ready':
            if time.monotonic()>deadline:raise TimeoutError(code)
            time.sleep(.2)
    def shot(name):
        d.command('UI:setDirty(top(),"ui");UI:forceRePaint();return true');time.sleep(.5);d.shot(out/(name+'.png'))
    d.wait_driver();d.wait_companion()
    d.command('ReaderPanel.close();FinishUI.closeSheet();while SettingsView.active do SettingsView.active:close() end;Library.companion.setupLater();AccountView.open();AccountView.active:command("account.signOut",{});return true')
    wait('return not AccountView.active.busy and not AccountView.active.state.signedIn and "ready" or "pending"')
    shot('signed-out')
    d.command('AccountView.active:close();return true')
    spec=importlib.util.spec_from_file_location('native_info_kit',ROOT/'tools/e2e/kit.py')
    kit=importlib.util.module_from_spec(spec);sys.modules[spec.name]=kit;spec.loader.exec_module(kit)
    with tempfile.TemporaryDirectory() as temp:
        generated=Path(temp)/'books';book=kit.generate(generated)[0]
        source=generated/book['file'];target=Path(temp)/'Unindexed.epub'
        with zipfile.ZipFile(source) as original,zipfile.ZipFile(target,'w') as result:
            for item in original.infolist():
                data=original.read(item.filename)
                if item.filename.endswith('.opf'):
                    text=data.decode().replace('<dc:title>'+html.escape(book['title'])+'</dc:title>','<dc:title>The Unindexed Notebook</dc:title>')
                    text=text.replace('</metadata>','<dc:description>'+html.escape('<p>A notebook found beside the orchard. A reader follows its <em>handwritten clues</em> & discovers why each ordinary day deserves to be remembered.</p>')+'</dc:description></metadata>')
                    data=text.encode()
                if item.filename=='OEBPS/cover.png':
                    cover=Image.new('RGB',(360,540),'#d0d0d0');draw=ImageDraw.Draw(cover)
                    draw.rectangle((16,16,343,523),outline='black',width=4)
                    for font_path in ['/System/Library/Fonts/Supplemental/Georgia.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf']:
                        try:face=ImageFont.truetype(font_path,32);break
                        except OSError:pass
                    else:face=ImageFont.load_default(size=32)
                    for j,line in enumerate(['THE','UNINDEXED','NOTEBOOK']):draw.text((180,84+j*48),line,font=face,fill='black',anchor='mt')
                    draw.rectangle((70,290,290,445),fill='#333333')
                    for y in range(315,430,24):draw.line((94,y,266,y),fill='white',width=3)
                    encoded=io.BytesIO();cover.save(encoded,format='PNG');data=encoded.getvalue()
                result.writestr(item,data)
        d.shell('mkdir','-p','/sdcard/Documents');d.push(target,BOOK)
    d.command('Library.open({local_path='+json.dumps(BOOK)+'});return true')
    wait('local ui=liveUI();return ui and ui.document and ui.document.file=='+json.dumps(BOOK)+' and ui.statistics and ui.statistics.id_curr_book and "ready" or "pending"')
    md5,book_id,pages=d.command('local ui=liveUI();return ui.doc_settings:readSetting("partial_md5_checksum")..":"..ui.statistics.id_curr_book..":"..ui.document:getPageCount()').split(':')
    identity={'md5':md5,'id':int(book_id),'pages':int(pages)}
    d.command('liveUI():onClose();return true')
    d.shell('am','force-stop','org.koreader.launcher');d.shell('am','force-stop',PACKAGE)
    with tempfile.TemporaryDirectory() as temp:
        dbpath=Path(temp)/'statistics.sqlite3';d.adb('pull','/sdcard/koreader/settings/statistics.sqlite3',dbpath)
        with sqlite3.connect(dbpath) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('DELETE FROM page_stat_data WHERE id_book=?',(identity['id'],))
            first=1795435200 # 2026-11-23 12:00 UTC: fixed synthetic first read
            db.execute('INSERT INTO page_stat_data(id_book,page,start_time,duration,total_pages) VALUES(?,?,?,?,?)',(identity['id'],1,first,3600,identity['pages']))
            db.execute('INSERT INTO page_stat_data(id_book,page,start_time,duration,total_pages) VALUES(?,?,?,?,?)',(identity['id'],2,first+86400,300,identity['pages']))
            db.execute('UPDATE book SET total_read_time=0,total_read_pages=0 WHERE id=?',(identity['id'],))
        db.close();d.push(dbpath,'/sdcard/koreader/settings/statistics.sqlite3')
        d.shell('rm','-f','/sdcard/koreader/settings/statistics.sqlite3-wal','/sdcard/koreader/settings/statistics.sqlite3-shm')
    d.shell('am','start','-n',PACKAGE+'/.LauncherActivity');d.shell('am','start','-n','org.koreader.launcher/.MainActivity')
    d.wait_driver();d.wait_companion()
    d.command('Library.companion.setupLater();Library.open({local_path='+json.dumps(BOOK)+'});return true')
    wait('local ui=liveUI();return ui and ui.document and ui.document.file=='+json.dumps(BOOK)+' and "ready" or "pending"')
    d.command('local doc=liveUI().document;doc._nitsCover=doc.getCoverPageImage;doc._nitsCoverCalls=0;doc.getCoverPageImage=function(self,...) self._nitsCoverCalls=self._nitsCoverCalls+1;return self:_nitsCover(...) end;ReaderPanel.show(liveUI(),"book-info");return true')
    wait('local s=ReaderPanel.sheet;return s and s.model.started and s.model.time=="1 h 05 m" and "ready" or "pending"')
    actual=d.command('local s=ReaderPanel.sheet;assert(LibraryAdapter.owner()=="device-local");assert(not s.model.key,"book must remain outside the indexed library roots");assert(s.document_cover and s.document_cover:getWidth()==360,"embedded document cover");assert(liveUI().document._nitsCoverCalls==1,"cold rebuild must reuse the cover");assert(s.model.title=="The Unindexed Notebook");assert(s.model.started=="23 Nov 2026",s.model.started);assert(s.model.description=='+json.dumps(DESCRIPTION)+',s.model.description);return s.model.started.." / "..s.model.time.." / "..s.model.description')
    shot('book-info-signed-out-unindexed')
    d.command('ReaderPanel.close();liveUI().statistics.book_read_time=0;liveUI().statistics.book_read_pages=0;ReaderPanel.show(liveUI(),"book-info");return true')
    wait('return ReaderPanel.sheet.model.time=="1 h 05 m" and "ready" or "pending"')
    d.command('assert(ReaderPanel.sheet.document_cover);assert(liveUI().document._nitsCoverCalls==2);return true')
    shot('book-info-zero-session-counter')
    d.command('local s=ReaderPanel.sheet;ReaderPanel.close();assert(not s.document_cover,"sheet must release its native image on close");return true')
    (out/'checks.json').write_text(json.dumps({'signed_out':True,'unindexed_path':BOOK,'library_key':None,'first_read':'2026-11-23','reading_seconds':3900,'description':DESCRIPTION,'zero_session_keeps_saved_total':True,'embedded_cover':True,'one_cover_decode_per_open':True,'actual':actual},indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();review(Emulator(a.serial),a.out)
