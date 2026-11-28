// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.BatteryManager
import android.os.SystemClock
import java.io.File
import java.time.Instant
import java.time.ZoneId

/** Only build.py copies this accelerated recorder fixture into the test-only emulator APK. */
class BatteryObservationFixture : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val pending=goAsync()
        BulkWork.executor.execute {
            val output=File(Worker.root(),"battery-observation-fixture.lua")
            try {
                val app=context.applicationContext
                val store=StatsStore.get(app)
                val zone=ZoneId.systemDefault()
                val realNow=System.currentTimeMillis()
                val midnight=Instant.ofEpochMilli(realNow).atZone(zone).toLocalDate().atStartOfDay(zone).toInstant().toEpochMilli()
                val h=3_600_000L
                val base=midnight-51*h
                var time=base;var level=100;var plugged=false
                val recorder=StatsRecorder(app,Prefs(app),{time},{1_000_000+time-base},{
                    Intent(Intent.ACTION_BATTERY_CHANGED).putExtra(BatteryManager.EXTRA_LEVEL,level)
                        .putExtra(BatteryManager.EXTRA_SCALE,100).putExtra(BatteryManager.EXTRA_PLUGGED,if(plugged) BatteryManager.BATTERY_PLUGGED_USB else 0)
                })
                val book=Intent().putExtra("open","1").putExtra("content","text").putExtra("reading","1")
                synchronized(store) {
                    for(table in listOf("snap","daily","daily_cat","meta")) store.writableDatabase.delete(table,null,null)
                    // Drive observations explicitly; the accelerated recorder must not
                    // register a real receiver that could race the controlled clocks.
                    recorder.record(Snap.START)
                    try {
                        if(intent.getStringExtra("scenario")=="empty") {
                            time=realNow;level=90;recorder.record(Snap.START)
                        } else if(intent.getStringExtra("scenario")=="plugged") {
                            time=realNow-90*60_000;level=90;plugged=true;recorder.record(Snap.START);recorder.onStats(book)
                            for(step in 1..18) { time=realNow-(90-step*5)*60_000L;recorder.onStats(book) }
                            recorder.record("screen_off")
                        } else {
                            fun off(hour:Long,pct:Int,charging:Boolean=false) {
                                time=base+hour*h;level=pct;plugged=charging;recorder.record("screen_off")
                            }
                            fun read(hour:Long,pct:Int) { time=base+hour*h;level=pct;plugged=false;recorder.onStats(book) }
                            off(0,100);off(12,94);read(22,89);read(23,85);off(24,81)
                            off(36,75);read(46,70);read(47,66);off(48,62,true)
                            off(49,81,true);off(50,100)
                            val end=realNow-60_000
                            val start=end-90*60_000
                            check(start>base+50*h) { "fixture needs the first ninety minutes of today to have elapsed" }
                            time=start;level=96;plugged=false;recorder.record("screen_off");recorder.onStats(book)
                            // No ACTION_BATTERY_CHANGED callbacks: normal foreground STATS
                            // batches must sample the changing battery supplier themselves.
                            for(step in 1..18) {
                                time=start+step*5*60_000L;level=96-step/3;recorder.onStats(book)
                            }
                            recorder.record("screen_off");time=realNow;recorder.record("screen_off")
                        }
                    } finally { recorder.stop() }
                    // Return to an actual current observation without inventing continuity
                    // from the accelerated clock to the emulator's monotonic clock.
                    store.insert(Snap(realNow,Snap.START,90,intent.getStringExtra("scenario")=="plugged",true,wmode="jit",elapsed=SystemClock.elapsedRealtime()))
                }
                val snapshot=store.batterySnapshot(realNow,zone)
                val tmp=File(output.parentFile,output.name+".part")
                tmp.writeBytes(LuaValue.encode(mapOf("state" to "ready","snapshot" to snapshot)))
                check(tmp.renameTo(output))
            } catch(t:Throwable) {
                output.parentFile?.mkdirs();output.writeBytes(LuaValue.encode(mapOf("state" to "failed","reason" to t.javaClass.simpleName)))
            } finally { pending.finish() }
        }
    }
}
