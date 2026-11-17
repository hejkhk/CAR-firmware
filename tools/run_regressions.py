"""Offline release checks. Requires Keil ARMCC, Unicorn and pyelftools; no board IO."""
from pathlib import Path
import argparse, json, os, subprocess, sys

p=argparse.ArgumentParser()
p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
p.add_argument('--out',type=Path,required=True)
args=p.parse_args();root=args.root.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
from test_environment import preflight
if preflight(root):
 print('REGRESSION_PREFLIGHT_FAILED: fix the listed environment before running the suite')
 sys.exit(2)
tests=[
 ('wifi_recovery',['tools/run_wifi_recovery_tests.py','--root',str(root),'--out',str(out/'wifi_recovery')]),
 ('runtime_budget',['tools/run_runtime_budget_tests.py','--root',str(root),'--out',str(out/'runtime_budget')]),
 ('build_isolation',['tools/check_test_build_isolation.py']),
 ('arm_idle',['tools/run_arm_idle_tests.py','--out',str(out/'arm_idle')]),
 ('wifi_link',['tools/run_wifi_link_tests.py','--root',str(root),'--out',str(out/'wifi_link')]),
 ('wifi_route',['tools/run_wifi_route_tests.py','--root',str(root),'--out',str(out/'wifi_route')]),
 ('route_admission',['tools/run_route_admission_tests.py','--root',str(root),'--out',str(out/'route_admission')]),
 ('wifi_config',['tools/check_wifi_config.py','--root',str(root),'--out',str(out/'wifi_config.json')]),
 ('stationary_distance',['tools/run_stationary_distance_tests.py','--root',str(root),'--out',str(out/'stationary_distance')]),
 ('odometry_schedule',['tools/run_odom_schedule_tests.py',str(root/'F407Project/Core/Src/vehicle_app.c'),str(out/'odometry_schedule')]),
 ('inertial_odometry',['tools/run_inertial_odometry_tests.py','--root',str(root),'--out',str(out/'inertial_odometry')]),
 ('inertial_protocol',['tools/run_inertial_protocol_tests.py',str(root),str(out/'inertial_protocol')]),
 ('inertial_reference',['tools/test_inertial_reference.py',str(out/'inertial_reference')]),
 ('autonomous_odometry',['tools/run_autonomous_odometry_tests.py','--root',str(root),'--out',str(out/'autonomous_odometry')]),
 ('review_followup',['tools/run_review_followup_tests.py','--root',str(root),'--out',str(out/'review_followup')]),
 ('review_hardening',['tools/run_review_hardening_tests.py','--root',str(root),'--out',str(out/'review_hardening')]),
 ('pc',['-m','unittest','discover','-s','PC','-p','test_*.py']),
 ('pc_layout',['tools/test_pc_layout.py']),
 ('full_audit_control',['tools/run_full_audit_tests.py','--root',str(root),'--out',str(out/'full_audit_control')]),
 ('full_audit_legacy',['tools/run_full_audit_legacy_tests.py','--root',str(root),'--out',str(out/'full_audit_legacy')]),
 ('odometry_capabilities',['tools/run_odometry_capability_tests.py','--root',str(root),'--out',str(out/'odometry_capabilities')]),
 ('firmware_recovery',['tools/run_firmware_reconnect_tests.py','--root',str(root),'--out',str(out/'firmware_recovery')]),
 ('control_profile',['tools/check_control_profile.py','--root',str(root),'--out',str(out/'control_profile.json')]),
 ('health_confirmation',['tools/run_health_confirmation_tests.py','--root',str(root),'--out',str(out/'health_confirmation')]),
 ('arm_config',['103arm/check_cubemx_ota.py']),
 ('imu_config',['103wit/check_cubemx_ota.py']),
 ('pps_config',['F407Project/Tests/check_pps_config.py']),
 ('pps',['F407Project/Tests/run_pps_tests.py']),
 ('sync',['F407Project/Tests/run_sync_test.py']),
 ('bridge',['F407Project/Tests/run_bridge_tests.py']),
 ('node',['103arm/Tests/run_node_tests.py']),
 ('node_boundaries',['tools/run_review_node.py',str(root),str(out/'node_boundaries')]),
 ('scanner',['tools/run_review_scanner.py',str(root),str(out/'scanner')]),
 ('release_semantics',['tools/test_release.py']),
 ('publisher',['tools/test_publish_firmware.py']),
 ('pr20_review',['tools/run_pr20_tests.py',str(root),str(out/'pr20_review')]),
 ('drive_profile',['tools/run_drive_tests.py',str(root),str(out/'drive_profile')]),
 ('optimization_fixes',['tools/run_optimization_tests.py',str(root),str(out/'optimization_fixes')]),
 ('link_boundaries',['tools/run_review_boundaries.py',str(root),str(out/'link_boundaries')]),
 ('stability',['F407Project/Tests/run_stability_review.py',str(root),'20261008']),
 ('flash_wait',['F407Project/Bootloader/tests/run_flash_wait_test.py','--out',str(out/'flash_wait')]),
 ('boot',['F407Project/Bootloader/tests/run.py','boot']),
 ('storage',['F407Project/Bootloader/tests/run.py','storage_bridge']),
 ('odometry',['tools/run_odometry_tests.py','--out',str(out/'odometry')]),
 ('odometry_read_guard',['tools/run_odom_read_guard_tests.py',str(root/'F407Project/Core/Src/motor_can.c'),str(out/'odometry_read_guard')]),
 ('odometry_reference',['tools/test_odometry_reference.py']),
 ('ota_node',['tools/run_ota_node_tests.py','--root',str(root),'--out',str(out/'ota_node')]),
 ('odometry_startup',['tools/run_odometry_startup_tests.py','--root',str(root),'--out',str(out/'odometry_startup')]),
 ('odometry_state',['tools/run_odometry_state_tests.py','--root',str(root),'--out',str(out/'odometry_state')]),
 ('odometry_review',['tools/run_odometry_review_tests.py','--out',str(out/'odometry_review')]),
 ('odometry_live',['tools/run_odometry_live_tests.py','--out',str(out/'odometry_live')]),
]
rows=[]
for name,argv in tests:
 cmd=[sys.executable,'-X','utf8',*argv]
 cp=subprocess.run(cmd,cwd=root,capture_output=True,text=True,encoding='utf-8',errors='replace')
 output=cp.stdout+cp.stderr;(out/(name+'.log')).write_text(output,encoding='utf-8')
 row=dict(test=name,command=subprocess.list2cmdline(cmd),cwd=str(root),exit=cp.returncode,output=output)
 rows.append(row);print(name,'EXIT',cp.returncode,flush=True)
 if cp.returncode:print(output[-2500:],flush=True)
(out/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
print('REGRESSION_SUITE',len(rows),'FAILURES',sum(bool(r['exit']) for r in rows))
sys.exit(1 if any(r['exit'] for r in rows) else 0)
