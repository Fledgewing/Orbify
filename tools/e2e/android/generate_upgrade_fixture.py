#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regenerate synthetic upgrade databases with the actual v0.11.4-rc.4 writer.

Requires the pinned KOReader/BookOrbit checkouts (tools/upstreams sync bookorbit koreader).
Uses a disposable source archive, no device or server. No real credentials are read.
"""
import gzip
import os
from pathlib import Path
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[3]
TAG='e7138c2d6f6070bf29ead29e0650149bbac8eb3f' # v0.11.4-rc.4
WRITER=r'''
package net.fledgewing.orbitcompanion
import org.junit.Test
import java.io.File
class UpgradeFixtureWriterTest {
 @Test fun writeFixture() {
  val root=File(System.getenv("BOOKSYNC_UPGRADE_FIXTURE"))
  for(bulk in listOf(false,true)) {
   val dir=File(root,if(bulk) "bulk" else "legacy").also { it.mkdirs() }
   CacheStore(dir,{},::JdbcSql).use { st ->
    st.own("fixture|https://library.invalid/api/v1")
    if(bulk) { st.setMeta("bulk_active",1);st.setMeta("bulk_complete",1);st.setMeta("bulk_at",1234) }
    st.transaction { for(i in 1L..10020L) {
     val row=mapOf("id" to i,"title" to "Synthetic book $i","authors" to listOf("Fixture author"),"readStatus" to "unread")
     st.putItem(row,1234)
     if(bulk) st.db().exec("INSERT INTO bulk_books(g,id,item) VALUES(1,?,?)",i,LuaValue.encode(row))
    } }
    st.db().exec("PRAGMA wal_checkpoint(TRUNCATE)")
   }
  }
 }
}
'''

def generate():
    out=ROOT/'shared/fixtures/upgrade-0.11.4'
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='booksync-tag-fixture-') as directory:
        work=Path(directory)
        archive=subprocess.check_output(['git','archive',TAG],cwd=ROOT)
        subprocess.run(['tar','-x','-C',work],input=archive,check=True)
        test=work/'android/companion/app/src/test/java/net/fledgewing/orbitcompanion/UpgradeFixtureWriterTest.kt'
        test.write_text(WRITER)
        env=dict(os.environ,BOOKSYNC_UPGRADE_FIXTURE=str(work/'fixture'))
        subprocess.run(['./gradlew','testDebugUnitTest','--tests','*UpgradeFixtureWriterTest'],cwd=work/'android/companion',env=env,check=True)
        for name,target in [('bulk','orbit.db.gz'),('legacy','orbit-legacy.db.gz')]:
            with gzip.GzipFile(str(out/target),'wb',mtime=0) as zipped:
                zipped.write((work/'fixture'/name/'orbit.db').read_bytes())
    script=r'''
local f=assert(io.open('upstream/bookorbit/koreader-plugin/bookorbit.koplugin/main.lua'));local text=f:read('*a');f:close()
local source=assert(text:match('BookOrbit.default_settings = (%b{})'))
local settings=assert(setfenv(assert(loadstring('return '..source)),{SYNC_STRATEGY={PROMPT=1,DISABLE=3}}))()
settings.server_url='https://library.invalid/api/v1';settings.username='fixture';settings.userkey=string.rep('a',32)
settings.catalog_detail_cache={description=string.rep('x',70000)}
local dump=dofile('upstream/koreader/frontend/dump.lua')
local function save(name,value)
 local f=assert(io.open('shared/fixtures/upgrade-0.11.4/'..name,'w'))
 f:write('-- Synthetic state generated with the native writer pinned by v0.11.4-rc.4.\nreturn '..dump(value)..'\n');f:close()
end
save('settings.reader.lua',{bookorbit=settings,orbit_android={osm_saved_plugin={sync_forward=1,sync_backward=3}}})
save('opds.lua',{servers={{url='https://library.invalid/api/v1/opds',username='fixture-opds',password='synthetic-password'}}})
'''
    subprocess.run(['luajit','-'],input=script,text=True,cwd=ROOT,check=True)

if __name__=='__main__': generate()
