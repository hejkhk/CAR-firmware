import sys,json
from pathlib import Path
root=Path(sys.argv[1]).resolve();expected=sys.argv[2];sys.path.insert(0,str(root/'PC'))
from test_firmware_update import OneClickTests,status,ota_image

t=OneClickTests();t.setUp();t.verified()
t.s.verified_image=dict(t.s.verified_image,version=8,image=ota_image(1,8));t.reply(status(mode=2,epoch=2))
wrong_candidate_query = t.sent[-1][1][0] == 0x30
u=OneClickTests();u.setUp();u.verified();u.reply(status(mode=2,epoch=2));u.reply(u.flash());u.reply()
submitted_locked=u.flow.busy
u.flow.event('halt','连接已断开')
reconnect_locked=u.flow.busy
observed=dict(candidate_replacement_reaches_activation_query=wrong_candidate_query,
              submitted_install_locked=submitted_locked,disconnect_preserves_lock=reconnect_locked)
print(json.dumps(observed,sort_keys=True))
wanted=({'candidate_replacement_reaches_activation_query':True,'submitted_install_locked':False,'disconnect_preserves_lock':False}
        if expected=='baseline' else {'candidate_replacement_reaches_activation_query':False,'submitted_install_locked':True,'disconnect_preserves_lock':True})
if observed!=wanted:raise SystemExit('PROBE_RESULT_MISMATCH')
print(expected.upper()+'_BEHAVIOR_CONFIRMED')
