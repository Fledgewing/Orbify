"""Read catalog state through the production PageJournal/Catalog implementation."""
import functools,json,os,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
_BINARIES=[]
@functools.lru_cache(None)
def program(checkout):
    headers=os.environ.get('ARDUINOJSON_DIR')
    if not headers:
        headers=next((Path(checkout)/'.pio/libdeps').glob('*/ArduinoJson/src'))
    directory=tempfile.TemporaryDirectory(prefix='booksync-catalog-state-');_BINARIES.append(directory)
    exe=Path(directory.name)/'probe';core=ROOT/'xteink/orbify/core'
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-O1','-I'+str(headers),'-I'+str(core),
        str(Path(__file__).with_suffix('.cpp')),str(core/'PageJournal.cpp'),str(core/'BulkCatalog.cpp'),
        str(core/'CatalogCache.cpp'),'-o',str(exe)],check=True,capture_output=True)
    return exe
class CatalogState:
    def __init__(self,ctx,card):
        self.exe=program(ctx.sim.program.parents[3]);self.root=card.crosspoint/'orbify-catalog'
    def _call(self,mode,*args):
        r=subprocess.run([str(self.exe),str(self.root),mode,*map(str,args)],capture_output=True)
        assert r.returncode in (0,2),'read-only production catalog probe failed'
        return r.stdout if r.returncode==0 else None
    def generation(self):
        value=self._call('read','bulk/active');return value.decode() if value is not None else None
    def complete(self):
        g=self.generation();return bool(g and self._call('read','bulk/'+g+'/complete') is not None)
    def books(self,ids):
        value=self._call('books',*ids);assert value is not None,'published catalog cannot serve saved book records'
        return json.loads(value)
