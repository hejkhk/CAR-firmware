"""Small live production-code probes; full suites and commands are in VERIFICATION.txt."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
mode = sys.argv[1]
roots = {'baseline': ROOT/'validation_runs/code_optimization_20261017/baseline',
         'modified': ROOT,
         'rollback': ROOT/'validation_runs/code_fixes_20261017/rollback_copy'}
root = roots[mode]
sys.path.insert(0, str(root/'PC'))
from pc_vqf_module import FrameParser, build_frame
from vehicle_session import VehicleSession
from test_vehicle import status

packet = bytes.fromhex('aa5599010600') + build_frame(0xc0, 23, b'\0\3')
recovered = FrameParser().feed(packet) == [(0xc0, 23, b'\0\3')]
session = VehicleSession(lambda *a:7, lambda *a:None, lambda *a:None, lambda:100.0)
seq = session.request(b'\1')
rejected = not session.receive(0xc0, seq, status(), received_at=99.9)
if mode == 'rollback':
    import hashlib, json
    hashes = json.loads((Path(__file__).parent/'BASELINE_HASHES.json').read_text(encoding='utf-8'))
    restored = all(hashlib.sha256((root/p).read_bytes()).hexdigest()==h for p,h in hashes.items())
    print(f'ROLLBACK parser_recovered={int(recovered)} stale_rejected={int(rejected)} restored={int(restored)}')
    sys.exit(not(restored and not recovered and not rejected))
print(f'{mode.upper()} parser_recovered={int(recovered)} stale_rejected={int(rejected)}')
sys.exit(not(recovered and rejected))
