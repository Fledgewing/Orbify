#!/usr/bin/env python3
"""Accounting replay calibrated to 1057's full eink-qemu run, not SDL malloc.

The observed trough already includes Wi-Fi, Tailscale, TLS, SD and the catalog.
Only credit changed reservations; this cannot predict fragmentation or replace
the complete firmware gate. The previous isolated driver credit missed these
concurrent lifetimes and used the wrong S3 timer-stack reservation.
"""
import ast
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'xteink/tailnet/tailnet_build.py'
tree = ast.parse(path.read_text())
node = next(n.value for n in tree.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'SWITCHES' for t in n.targets))
settings = {ast.literal_eval(k): ast.literal_eval(v) for k, v in zip(node.keys, node.values)}
# Stack requested / peak used in the diagnostic S3 run at first HTTPS completion.
tasks = {'ESP_TIMER': (8704, 976), 'TCPIP': (4608, 1680),
         'SYS_EVT': (4608, 1924), 'TMR_SVC': (3120, 744)}
for column in (1, 2):
    savings = 0
    for task, (original, used) in tasks.items():
        configured = settings['TAILNET_STACK_' + task][column]
        size = configured if settings['TAILNET_TASK_STACK_WRAP'][column] and configured else original
        assert size - used >= 768, (task, size, used)
        savings += original - size
    lazy = sum(n for name, n in (('DICT_STACK', 4452), ('BIDI', 3072), ('FONT_SCAN', 2052))
               if settings['CROSSINK_TAILNET_' + name + '_ON_DEMAND'][column])
    # Bound alignment and the linked task-size table conservatively. The
    # candidate's measured internal total grew by 8,280 bytes, not 9,576.
    lazy_credit = min(lazy, 9216)
    table_cost = 1536 if settings['TAILNET_TASK_STACK_WRAP'][column] else 0
    # Font prewarming is used by foreground progress rendering: moving it out
    # of BSS does not remove its live peak. Include that transient plus margin.
    foreground_peak = 3072
    recovery_state = 64  # Measured S3 BSS delta of the bounded 16-peer data timers.
    modeled_minimum = 23708 + savings + lazy_credit - table_cost - foreground_peak - recovery_state
    assert modeled_minimum >= 32768 + 4096, modeled_minimum
    print(f'S3 calibrated accounting: baselineMin=23708 taskSaving={savings} '
          f'recoveryBss={recovery_state} conservativeMin={modeled_minimum}; largest block requires firmware measurement')
