"""Read-only offline test preflight. No device access, dependency installation or source mutation."""
from pathlib import Path
import argparse, importlib.util, json, sys

def preflight(root, check_source=False):
    missing=[]
    print('PYTHON',sys.executable)
    for name in ('serial','numpy','matplotlib','unicorn','elftools'):
        spec=importlib.util.find_spec(name)
        print('DEPENDENCY',name,spec.origin if spec else 'MISSING')
        if spec is None:missing.append(name)
    for path in (Path(r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe'),Path(r'C:\Keil_v5\UV4\UV4.exe')):
        print('TOOL',path,'OK' if path.is_file() else 'MISSING')
        if not path.is_file():missing.append(str(path))
    if missing:
        print('Install Python requirements with the SAME interpreter:')
        print('"'+sys.executable+'" -m pip install -r "'+str(root/'tools/requirements-test.txt')+'"')
        print('Firmware tests also require licensed Keil ARMCC5 and UV4 at the printed paths.')
    drift=[]
    if check_source:
        spec=importlib.util.spec_from_file_location('release_inputs',root/'F407Project/Bootloader/release_inputs.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        manifest=json.loads((root/'F407Project/Bootloader/release/BUILD_MANIFEST.json').read_text(encoding='utf8'))
        current=module.source_inputs(root);expected=manifest['source_sha256']
        drift=sorted(k for k in current.keys()|expected.keys() if current.get(k)!=expected.get(k))
        print('SOURCE_SNAPSHOT','MATCH' if not drift else 'DIFF',len(drift))
        for path in drift:print('  CHANGED/ADDED/REMOVED',path)
        if drift:print('Keep local settings. Build/check a canonical Git snapshot, or intentionally rebuild the package; do not omit project files from verification.')
    return 1 if missing or drift else 0

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);parser.add_argument('--check-source',action='store_true')
    args=parser.parse_args();sys.exit(preflight(args.root.resolve(),args.check_source))
