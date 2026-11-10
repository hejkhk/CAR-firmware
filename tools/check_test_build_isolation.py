"""Guard compiler subprocess working directories against root .o pollution."""
from pathlib import Path
import ast
root=Path(__file__).resolve().parents[1]
names=['tools/run_autonomous_odometry_tests.py','tools/run_health_confirmation_tests.py','tools/run_inertial_odometry_tests.py','tools/run_odometry_live_tests.py','tools/run_odometry_review_tests.py','tools/run_odometry_startup_tests.py','tools/run_odometry_tests.py','tools/run_review_node.py','tools/run_review_scanner.py','tools/run_stationary_distance_tests.py','tools/test_inertial_reference.py','F407Project/Tests/run_bridge_tests.py','103arm/Tests/run_node_tests.py','F407Project/Bootloader/tests/run.py','F407Project/Tests/run_pps_tests.py','F407Project/Tests/run_sync_test.py','tools/run_arm_idle_tests.py']
checked=0
for name in names:
 tree=ast.parse((root/name).read_text('utf-8-sig'))
 calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='run' and n.args and isinstance(n.args[0],ast.Name) and n.args[0].id=='cmd']
 assert calls,name
 for call in calls:
  assert any(k.arg=='cwd' for k in call.keywords),(name,call.lineno)
  checked+=1
print('COMPILER_CWD_GUARD files='+str(len(names))+' calls='+str(checked)+' PASS')
