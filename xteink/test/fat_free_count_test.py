#!/usr/bin/env python3
"""Compile the pinned SdFat implementation; count real FAT sector reads."""
import ast,os,subprocess,sys,tempfile
from pathlib import Path
here=Path(__file__).resolve().parent
up=Path(sys.argv[1]).resolve()
sources=sorted((up/'.pio/libdeps').glob('*/SdFat/src'))
assert sources,'SdFat not found: install the pinned PlatformIO dependencies first'
src=sources[0]
script=ast.parse((here.parent/'tailnet/tailnet_build.py').read_text())
defines=next(ast.literal_eval(node.value) for node in ast.walk(script)
 if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_global_defines' for t in node.targets))
maintain=dict(defines).get('MAINTAIN_FREE_CLUSTER_COUNT',0)
with tempfile.TemporaryDirectory() as tmp:
 program=Path(tmp)/'free-count'
 cmd=[os.environ.get('CXX','c++'),'-std=c++17','-O2','-DENABLE_ARDUINO_FEATURES=0',
  '-DENABLE_ARDUINO_SERIAL=0','-DENABLE_ARDUINO_STRING=0','-DUSE_BLOCK_DEVICE_INTERFACE=1',
  '-DSPI_DRIVER_SELECT=3','-DUSE_SEPARATE_FAT_CACHE=1','-DUSE_UTF8_LONG_NAMES=1',f'-DMAINTAIN_FREE_CLUSTER_COUNT={maintain}',
  '-DEXPECT_BOUNDED_FREE_COUNT','-include',str(here/'sdfat_stubs/Host.h'),'-I'+str(src),
  str(here/'fat_free_count_test.cpp'),*[str(p) for folder in ('FatLib','common') for p in sorted((src/folder).glob('*.cpp'))],'-o',str(program)]
 build=subprocess.run(cmd,capture_output=True,text=True)
 assert build.returncode==0,build.stderr
 result=subprocess.run([program],capture_output=True,text=True)
 print(result.stdout,end='')
 assert result.returncode==0,'free-space queries rescanned FAT or returned an incorrect cluster count: '+result.stderr
