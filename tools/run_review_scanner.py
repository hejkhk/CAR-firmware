"""Production ARM C + mocked HAL: quarantine skip, bounded scans, mailbox backpressure."""
from pathlib import Path
import json
import struct
import subprocess
import sys
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile

root = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
a = root / '103arm'
prefix = (a / 'Tests/node_test.c').read_text(encoding='utf-8-sig').split('int main(void){', 1)[0]
prefix = prefix.replace('static unsigned transmitted,stop_count,motion_count;',
                        'static unsigned transmitted,stop_count,motion_count;\n'
                        'static unsigned last_node,last_fn,mailboxes=3,fail_send;')
prefix = prefix.replace('{return 3;}', '{return mailboxes;}')
prefix = prefix.replace('{transmitted++;if(p[2]==0xFC)',
                        '{if(fail_send)return HAL_ERROR;last_node=p[1];last_fn=p[2];transmitted++;if(p[2]==0xFC)')
harness = prefix + r'''
static void clean(void){
 simulated=1000000;last_host=last_loop=simulated;debug_until=0;
 waiting=raw_wait=used=expected=reply_len=raw_reply_len=0;
 tx_busy=uart_error=stop_pending=0;uh=ut=dp=ch=ct=rh=rt=0;
 host_lost=debug_mode=0;stop_node=echo_node=7;next_query=simulated;
 query_node=slow_node=1;slow_index=fast_turn=0;
 transmitted=stop_count=motion_count=last_node=last_fn=fail_send=0;mailboxes=3;
 can_errors=timeouts=0;
 memset(node_quarantine_until,0,sizeof(node_quarantine_until));
 memset(system_at,0,sizeof(system_at));memset(tx,0,sizeof(tx));
 memset(&parser,0,sizeof(parser));
}
static void system_reply(void){
 uint8_t data[46];CanRx c;unsigned i,off;
 memset(data,0,sizeof(data));data[0]=0xC5;data[1]=expect_node;data[2]=0x31;data[3]=1;
 for(i=0;i<44;i++)data[44]=(uint8_t)(data[44]+data[i]);data[45]=0x5C;
 memset(&c,0,sizeof(c));c.id=expect_node;c.us=simulated+1000;
 for(off=0;off<46;off+=8){c.n=(uint8_t)(46-off>8?8:46-off);memcpy(c.p,data+off,c.n);can_receive(&c);}
}
int main(void){
 unsigned i,mask;
 clean();ArmNode_Process();CHECK(transmitted==1&&query_node==2&&last_node==1&&last_fn==0x31);
 clean();node_quarantine_until[0]=simulated+250000;ArmNode_Process();
 CHECK(transmitted==1&&last_node==2&&query_node==3&&last_fn==0x31);
 /* A missing J1 no longer ages healthy J2-J6 out of the 250ms window. */
 clean();node_quarantine_until[0]=simulated+1000000;
 for(i=0;i<36;i++){
  last_host=last_loop=simulated;ArmNode_Process();
  if(waiting){CHECK(expect_node!=1);system_reply();}
  tx_busy=0;simulated+=6000;
 }
 mask=0;for(i=0;i<6;i++)if(system_at[i]&&simulated-system_at[i]<250000)mask|=1u<<i;
 CHECK(mask==0x3E&&transmitted>=30);
 clean();debug_mode=1;debug_until=simulated+2000000;fast_turn=1;
 node_quarantine_until[0]=simulated+250000;ArmNode_Process();
 CHECK(transmitted==1&&last_node==2&&last_fn==arm_queries[0]&&slow_node==3&&fast_turn==0);
 clean();for(i=0;i<6;i++)node_quarantine_until[i]=simulated+250000;
 ArmNode_Process();CHECK(!waiting&&transmitted==0&&query_node==1&&next_query>simulated);
 clean();debug_mode=1;debug_until=simulated+2000000;fast_turn=1;slow_index=ARM_QUERY_COUNT-1;
 for(i=0;i<6;i++)node_quarantine_until[i]=simulated+250000;
 ArmNode_Process();CHECK(!waiting&&transmitted==0&&slow_node==1&&slow_index==0&&next_query>simulated);
 /* At the exact quarantine end the node is eligible again. */
 clean();node_quarantine_until[0]=simulated;ArmNode_Process();CHECK(last_node==1&&transmitted==1);
 /* Busy mailbox does not falsely advance a healthy node/lane. */
 clean();mailboxes=0;ArmNode_Process();CHECK(!waiting&&query_node==1&&fast_turn==0&&transmitted==0);
 mailboxes=3;ArmNode_Process();CHECK(last_node==1&&query_node==2&&transmitted==1);
 clean();node_quarantine_until[0]=simulated+250000;mailboxes=0;ArmNode_Process();
 CHECK(query_node==2&&transmitted==0);mailboxes=3;ArmNode_Process();CHECK(last_node==2&&query_node==3);
 clean();fail_send=1;ArmNode_Process();CHECK(query_node==1&&transmitted==0&&can_errors==1);
 fail_send=0;ArmNode_Process();CHECK(last_node==1&&query_node==2);
 /* Startup echo must not hold all later scans behind a quarantined node. */
 clean();echo_node=1;node_quarantine_until[0]=simulated+250000;ArmNode_Process();
 CHECK(last_node==2&&last_fn==0x6F&&echo_node==3);
 clean();echo_node=1;for(i=0;i<6;i++)node_quarantine_until[i]=simulated+250000;
 ArmNode_Process();CHECK(echo_node==7&&transmitted==0);
 clean();stop_node=1;node_quarantine_until[0]=simulated+250000;ArmNode_Process();
 CHECK(transmitted==1&&last_fn==0xFC&&last_node==1);
 clean();raw_wait=2;raw_seq=99;raw_node=1;raw_fn=0x20;node_quarantine_until[0]=simulated+250000;
 ArmNode_Process();CHECK(tx[3]==99&&tx[6]==4&&raw_wait==0&&transmitted==0);
 clean();req(0x10,41);CHECK(reply[0]==2);req(0x11,2);CHECK(reply[0]==2);
 CHECK(motion_count==0);
 return failures;
}
'''
src = out / 'scanner_test.c'
src.write_text(harness, encoding='utf-8')
incs = [a/'Core/Inc', a/'Core/Src', root/'F407Project/Core/Inc', root/'F407Project/Core/Src',
        root/'F407Project/TimeSync', a/'Drivers/STM32F1xx_HAL_Driver/Inc',
        a/'Drivers/CMSIS/Include', a/'Drivers/CMSIS/Device/ST/STM32F1xx/Include']
axf = out / 'scanner_test.axf'
cmd = [r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe', '--cpu=Cortex-M3', '--fpu=SoftVFP',
       '--c99', '-O2', '--split_sections', '-DUSE_HAL_DRIVER', '-DSTM32F103xB',
       *['-I'+str(p) for p in incs], str(src), '-o', str(axf)]
p = subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent, capture_output=True, text=True)
(out/'build.log').write_text(p.stdout+p.stderr, encoding='utf-8')
assert p.returncode == 0, p.stdout+p.stderr
u = Uc(UC_ARCH_ARM, UC_MODE_THUMB|UC_MODE_MCLASS)
for addr, size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),
                   (0x40000000,0x30000),(0xe0000000,0x100000)]:
    u.mem_map(addr,size)
with axf.open('rb') as f:
    elf=ELFFile(f)
    for seg in elf.iter_segments():
        if seg['p_type']=='PT_LOAD' and seg['p_filesz']:
            u.mem_write(seg['p_vaddr'],seg.data())
    syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0)
u.reg_write(UC_ARM_REG_LR,0x30000001)
u.emu_start(syms['main']|1,0x30000000,count=100000000)
assert u.reg_read(UC_ARM_REG_PC)==0x30000000
rc=u.reg_read(UC_ARM_REG_R0)
count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little')
row={'command':subprocess.list2cmdline(cmd),'compile_exit':p.returncode,
     'assertions':count,'result':rc,'scope':'Production C + mocked HAL + Unicorn; not hardware'}
(out/'results.json').write_text(json.dumps(row,indent=2),encoding='utf-8')
print('SCANNER ARM_ASSERTIONS',count,'RESULT',rc)
sys.exit(1 if rc else 0)
