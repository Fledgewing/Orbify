#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build deterministic setup acquisition in an external fixture tree only."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile
from build import build, ROOT


def prepare(out, koreader, apksigner):
    apk=build(out)
    cert=subprocess.check_output([str(apksigner),'verify','--print-certs',str(apk)],text=True)
    digest=re.search(r'certificate SHA-256 digest: ([a-fA-F0-9]{64})',cert).group(1).upper()
    pin=':'.join(digest[i:i+2] for i in range(0,64,2))
    companion=out/'android/companion'
    sources=companion/'app/src/main/java/net/fledgewing/orbitcompanion'
    assets=companion/'app/src/main/assets';assets.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(koreader,assets/'setup-reader.apk')
    with tempfile.TemporaryDirectory() as directory:
        work=Path(directory)
        subprocess.run(['bash',str(ROOT/'android/koreader/package.sh'),'shared',str(work/'plugin.zip')],check=True,capture_output=True)
        with zipfile.ZipFile(work/'plugin.zip') as archive:archive.extractall(work)
        policy=work/'orbit.koplugin/ko/companion.lua'
        text,count=re.subn(r'\["(?:[0-9A-F]{2}:){31}[0-9A-F]{2}"\] = true',f'["{pin}"] = true',policy.read_text())
        assert count==1;policy.write_text(text)
        with zipfile.ZipFile(assets/'setup-plugin.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for path in (work/'orbit.koplugin').rglob('*'):
                if path.is_file():archive.write(path,path.relative_to(work))
    shutil.copyfile(Path(__file__).with_name('SetupInstallFixture.kt'),sources/'SetupInstallFixture.kt')
    installers=sources/'Installers.kt'
    installers.write_text(installers.read_text().replace('val r = koreaderRun(app)','val r = SetupInstallFixture.koreader(app)',1).replace('                pluginRun()','                SetupInstallFixture.connector()',1))
    patch=sources/'PatchInstaller.kt'
    patch.write_text(patch.read_text().replace('                run()','                SetupInstallFixture.patch(app)',1).replace('private fun unpack(','internal fun unpack('))
    inline=sources/'SetupInline.kt'
    # FLAG_SECURE remains in shipping sources. Permit native screenshots in this disposable APK.
    inline.write_text(inline.read_text().replace('a.window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)','Unit // emulator capture only'))
    core=sources/'Core.kt'
    core.write_text(core.read_text().replace('fun tailscaleVpnUp(ctx: Context): Boolean {','fun tailscaleVpnUp(ctx: Context): Boolean { return true }\n    private fun originalTailscaleVpnUp(ctx: Context): Boolean {',1))
    pages=sources/'Pages.kt'
    pages.write_text(pages.read_text().replace('val tsState = Net.appState(ctx, Net.TAILSCALE_PKG)','val tsState = AppState.OK',1))
    subprocess.run(['./gradlew','clean','assembleDebug'],cwd=companion,check=True)
    return apk

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--koreader',type=Path,required=True);p.add_argument('--apksigner',type=Path,required=True)
    a=p.parse_args();print(prepare(a.out.resolve(),a.koreader,a.apksigner))
