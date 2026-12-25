#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Provision a blank disposable emulator card using a running shape seed's ports.

Calls the authoritative runner's unchanged seed-e2e implementation, which
refuses a card that already has an identity. No credentials or origins print.
"""
import argparse,importlib.machinery,importlib.util,json,sys
from pathlib import Path
from types import SimpleNamespace
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--state',type=Path,required=True,help='shape seed server state')
parser.add_argument('--emulator-state',type=Path,required=True,help='disposable card root')
parser.add_argument('--runner',type=Path,required=True,help='authoritative tools/emu-loop')
parser.add_argument('--device',choices=['x3','x4pro'],required=True)
args=parser.parse_args()
try:
 assert (args.state/'ready').is_file()
 summary=json.loads((args.state/'numeric-summary.json').read_text());assert summary['books']==10020
 ports=json.loads((args.state/'ports.json').read_text());assert all(isinstance(ports[k],int) and 1024<=ports[k]<65536 for k in ['app','proxy'])
 loader=importlib.machinery.SourceFileLoader('refresh_shape_runner',str(args.runner.resolve()))
 spec=importlib.util.spec_from_loader(loader.name,loader);runner=importlib.util.module_from_spec(spec);sys.modules[loader.name]=runner;loader.exec_module(runner)
 original=runner.module
 def with_ports(path,name):
  module=original(path,name)
  if name=='emu_kit':module.ENV.update(APP_PORT=str(ports['app']),BOFAULT_PORT=str(ports['proxy']))
  return module
 runner.module=with_ports
 runner.seed_e2e(SimpleNamespace(state=args.emulator_state.resolve(),device=args.device,books=0))
except Exception:
 raise SystemExit('shape provisioning failed; private details suppressed')
print('PASS synthetic shape account provisioned on disposable card')
