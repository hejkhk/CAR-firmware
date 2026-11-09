"""Compile the exact candidate EKF C on ARMCC and execute in Unicorn (no board IO)."""
from pathlib import Path
import argparse
import json
import struct
import subprocess
import sys

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_PC

p = argparse.ArgumentParser()
p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
p.add_argument('--out', type=Path, required=True)
a = p.parse_args()
r, out = a.root.resolve(), a.out.resolve()
out.mkdir(parents=True, exist_ok=True)
c = r / 'F407Project/Core/Src/odometry_ekf.c'
h = r / 'F407Project/Core/Inc/odometry_ekf.h'
if not c.is_file() or not h.is_file():
    print('ODOMETRY_NOT_IMPLEMENTED: no EKF C core/header; physical_IO=0')
    sys.exit(2)
axf = out / 'odometry_test.axf'
cmd = [r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe', '--cpu=Cortex-M4',
       '--fpu=SoftVFP', '--c99', '-O2', '--split_sections',
       '-I'+str(h.parent), str(c), str(r/'F407Project/Tests/odometry_ekf_test.c'), '-o', str(axf)]
cp = subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent, capture_output=True, text=True, errors='replace')
row = dict(command=subprocess.list2cmdline(cmd), root=str(r),
           compile_exit=cp.returncode, compile_output=cp.stdout+cp.stderr, physical_IO=0)
if cp.returncode or 'warning:' in row['compile_output'].lower():
    (out/'results.json').write_text(json.dumps(row, indent=2), encoding='utf8')
    print(row['compile_output']); sys.exit(1)
u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
for addr, size in [(0, 0x200000), (0x20000000, 0x40000), (0x30000000, 4096)]:
    u.mem_map(addr, size)
with axf.open('rb') as f:
    elf = ELFFile(f)
    for seg in elf.iter_segments():
        if seg['p_type'] == 'PT_LOAD' and seg['p_filesz']:
            u.mem_write(seg['p_vaddr'], seg.data())
    symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP, 0x2003fff0)
u.reg_write(UC_ARM_REG_LR, 0x30000001)
u.emu_start(symbols['main'] | 1, 0x30000000, count=15000000000)
row.update(result=u.reg_read(UC_ARM_REG_R0), returned=u.reg_read(UC_ARM_REG_PC) == 0x30000000,
           assertions=int.from_bytes(u.mem_read(symbols['tests_run'], 4), 'little'),
           failure_line=int.from_bytes(u.mem_read(symbols['failure_line'], 4), 'little'),
           trace=struct.unpack('<8f', u.mem_read(symbols['trace_result'], 32)))
(out/'results.json').write_text(json.dumps(row, indent=2), encoding='utf8')
print('ODOMETRY_ARM assertions={assertions} result={result} returned={returned} failure_line={failure_line} physical_IO=0'.format(**row))
print('TRACE straight_x/y/yaw/bias circle_x/y/yaw/path:', row['trace'])
sys.exit(0 if row['result'] == 0 and row['returned'] else 1)
