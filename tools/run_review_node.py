from pathlib import Path
import sys, subprocess, json, hashlib, struct
ROOT=Path(sys.argv[1]).resolve()
OUT=Path(sys.argv[2]).resolve();OUT.mkdir(parents=True,exist_ok=True)
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
A=ROOT/'103arm'
sources=[A/'Core/Src/arm_node.c',A/'Core/Src/arm_motor.c',ROOT/'F407Project/Core/Src/vehicle_wire.c',A/'Tests/node_test.c']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
before={str(p):sha(p) for p in sources}
source=(A/'Core/Src/arm_node.c').read_text(encoding='utf-8-sig')
base=(A/'Tests/node_test.c').read_text(encoding='utf-8-sig')
prefix=base.split('int main(void){',1)[0]
assert '#include "arm_node.c"' in prefix and prefix.count('int main')==0
harness=prefix+r'''
volatile uint32_t observed[12];
static void clean(void) {
 simulated=1000000;last_host=last_loop=simulated;debug_until=0;
 waiting=raw_wait=used=expected=reply_len=0;tx_busy=uart_error=stop_pending=0;
 uh=ut=dp=ch=ct=rh=rt=0;host_lost=debug_mode=0;stop_node=echo_node=7;
 next_query=simulated+1000000;can_errors=uart_errors=timeouts=telemetry_drops=0;
 memset(tx,0,sizeof(tx));memset(reply,0,sizeof(reply));memset(&parser,0,sizeof(parser));
}
static void complete_reply(CanRx *c,uint64_t us) {
 unsigned i;memset(c,0,sizeof(*c));c->id=1;c->us=us;c->n=8;
 c->p[0]=0xC5;c->p[1]=1;c->p[2]=0x20;c->p[3]=1;
 for(i=0;i<6;i++)c->p[6]=(uint8_t)(c->p[6]+c->p[i]);
 c->p[7]=0x5C;
}
int main(void) {
 CanRx c;VW_Message m;uint64_t end;
 /* Arrival really exceeds deadline by 4500us. */
 clean();send_can(1,0x20,simulated);raw_wait=1;raw_seq=7;end=deadline;
 simulated=end+4500;last_loop=last_host=simulated;
 complete_reply(&c,simulated);cr[0]=c;ch=1;
 ArmNode_Process();
 observed[0]=(uint32_t)(c.us-end);observed[1]=timeouts;observed[2]=tx[6];
 CHECK(timeouts==1&&tx[6]==7); /* correct result should be NOT_READY/timeout */
 /* An already pending BUSY reply must retain ownership. */
 clean();send_can(1,0x20,simulated);raw_wait=1;raw_seq=7;tx_busy=1;
 memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=99;m.len=1;m.data[0]=5;
 request(&m,simulated);observed[3]=reply_seq;observed[4]=reply[0];
 complete_reply(&c,simulated+1000);can_receive(&c);
 observed[5]=reply_seq;observed[6]=reply[0];observed[7]=reply_len;
 CHECK(reply_seq==99&&reply[0]==4); /* BUSY seq99 must not be overwritten */
 /* Framed but unsupported/malformed business command is not valid keepalive. */
 clean();last_host=123;host_lost=1;
 memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=3;m.len=2;m.data[0]=0x7F;
 request(&m,simulated);observed[8]=(uint32_t)last_host;observed[9]=host_lost;
 CHECK(last_host==123&&host_lost==1);
 /* On-time ISR arrival may be processed after the deadline. */
 clean();send_can(1,0x20,simulated);raw_wait=1;raw_seq=7;end=deadline;
 complete_reply(&c,end-1);cr[0]=c;ch=1;
 simulated=end+4500;last_loop=last_host=simulated;ArmNode_Process();
 observed[10]=tx[6];observed[11]=timeouts;
 CHECK(tx[6]==0&&timeouts==0); /* do not fix by rejecting on foreground now */

 /* BUSY and asynchronous completion are each transmitted once, in ownership order. */
 clean();send_can(1,0x20,simulated);raw_wait=1;raw_seq=7;tx_busy=1;
 memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=99;m.len=1;m.data[0]=5;
 request(&m,simulated);complete_reply(&c,simulated+1000);can_receive(&c);
 tx_busy=0;ArmNode_Process();CHECK(tx[3]==99&&tx[6]==4);
 tx_busy=0;ArmNode_Process();CHECK(tx[3]==7&&tx[6]==0&&tx[7]==0x20);
 tx_busy=0;memset(tx,0,sizeof(tx));ArmNode_Process();CHECK(tx[0]==0);
 /* STOP owns its ACK, while an in-flight raw query owns its cancellation ACK. */
 clean();send_can(1,0x20,simulated);raw_wait=1;raw_seq=7;
 memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=100;m.len=1;m.data[0]=0x12;
 request(&m,simulated);ArmNode_Process();CHECK(tx[3]==100&&tx[6]==0&&tx[7]==0x12);
 tx_busy=0;ArmNode_Process();CHECK(tx[3]==7&&tx[6]==2&&tx[7]==0x20);
 /* Actual query/DMA start samples its own clock instead of an old caller now. */
 clean();send_can(2,0x20,simulated-5000);CHECK(deadline==simulated+40000);
 tx_busy=0;emit(0xD0,3,(const uint8_t *)"x",1,simulated-5000);CHECK(tx_started==simulated);
 /* The half-open CAN window excludes the deadline itself, not just later frames. */
 clean();send_can(1,0x20,simulated);complete_reply(&c,deadline);can_receive(&c);CHECK(waiting&&reply_len==0);
 clean();send_can(1,0x20,simulated);complete_reply(&c,deadline-1);can_receive(&c);CHECK(!waiting);
 /* Invalid known command lengths and arguments also cannot renew last_host. */
 clean();last_host=123;m.cmd=0x50;m.seq=9;m.len=2;m.data[0]=0x14;m.data[1]=2;
 request(&m,simulated);CHECK(last_host==123&&reply[0]==1);
 reply_len=0;m.len=1;m.data[0]=0x13;request(&m,simulated);CHECK(last_host==123);
 reply_len=0;m.len=1;m.data[0]=5;request(&m,simulated);CHECK(last_host==simulated);

 /* Fragments cannot cross the deadline or run backwards within one assembly. */
 clean();send_can(1,0x20,simulated);complete_reply(&c,simulated+10);
 {CanRx first=c;first.n=3;can_receive(&first);CHECK(waiting&&used==3);
  memcpy(c.p,first.p+3,5);c.n=5;c.us=simulated+9;can_receive(&c);CHECK(waiting&&used==3);
  c.us=deadline;can_receive(&c);CHECK(waiting&&used==3);
  c.us=simulated+11;can_receive(&c);CHECK(!waiting);}
 /* Same-node queued read gets an explicit BUSY after background timeout, not UART starvation. */
 clean();send_can(1,0x20,simulated);raw_wait=2;raw_seq=8;raw_node=1;raw_fn=0x20;
 simulated=deadline;last_loop=last_host=simulated;ArmNode_Process();
 simulated+=6000;last_loop=last_host=simulated;tx_busy=0;ArmNode_Process();
 CHECK(tx[3]==8&&tx[6]==4&&raw_wait==0);
 CHECK(motion_count==0);
 return (int)failures;
}
'''
if 'raw_reply_len' in source:
 harness=harness.replace('simulated=1000000;last_host', 'raw_reply_len=0;memset(node_quarantine_until,0,sizeof(node_quarantine_until));simulated=1000000;last_host')
(OUT/'baseline_node_test.c').write_text(base,encoding='utf-8')
(OUT/'current_node_repro.c').write_text(harness,encoding='utf-8')
incs=[A/'Core/Inc',A/'Core/Src',ROOT/'F407Project/Core/Inc',ROOT/'F407Project/Core/Src',ROOT/'F407Project/TimeSync',A/'Drivers/STM32F1xx_HAL_Driver/Inc',A/'Drivers/CMSIS/Include',A/'Drivers/CMSIS/Device/ST/STM32F1xx/Include']
rows=[]
for stem in ['baseline_node_test','current_node_repro']:
 axf=OUT/(stem+'.axf')
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB',*['-I'+str(p) for p in incs],str(OUT/(stem+'.c')),'-o',str(axf)]
 p=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True,encoding='utf-8',errors='replace')
 (OUT/(stem+'_build.log')).write_text(p.stdout+p.stderr,encoding='utf-8')
 assert p.returncode==0,p.stdout+p.stderr
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for address,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:
  u.mem_map(address,size)
 with axf.open('rb') as f:
  elf=ELFFile(f)
  for seg in elf.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
 u.emu_start(syms['main']|1,0x30000000,count=100000000)
 assert u.reg_read(UC_ARM_REG_PC)==0x30000000
 rc=u.reg_read(UC_ARM_REG_R0);count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little')
 row={'test':stem,'compile_command':subprocess.list2cmdline(cmd),'compile_exit':p.returncode,'assertions':count,'c_result':rc}
 print(stem.upper(),'ARM_ASSERTIONS',count,'RESULT',rc)
 if stem=='current_node_repro':
  values=list(struct.unpack('<12I',u.mem_read(syms['observed'],48)))
  row['observed']=values
  messages=[f'LATE_CAN lateness_us={values[0]} timeouts={values[1]} status={values[2]}',
   f'REPLY_OWNERSHIP before_seq={values[3]} before_status={values[4]} after_seq={values[5]} after_status={values[6]} after_len={values[7]}',
   f'INVALID_REQUEST last_host={values[8]} host_lost={values[9]}',
   f'ON_TIME_LATE_DISPATCH status={values[10]} timeouts={values[11]}']
  print('\n'.join(messages));row['literal_output']=messages
  # Values retained as literal diagnostic evidence, not expected bad behavior.
  # Correctness assertions must all pass in the repaired version.
 else:assert rc==0
 rows.append(row)
after={str(p):sha(p) for p in sources}
assert before==after
record={'date':'2026-10-08','scope':'Full production C included, ARMCC compiled, Unicorn ARM emulation with HAL mocks; not hardware/NVIC integration; no production source modifications','tests':rows,'sources_sha256':after,'source_unchanged':True,'counter_race':'static risk only, interrupt preemption not reproduced','stale_entry_time':'static timing risk; not individually reproduced'}
(OUT/'evidence.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
assert json.loads((OUT/'evidence.json').read_text(encoding='utf-8'))['source_unchanged']
print('REVIEW_NODE failures',sum(r['c_result'] for r in rows))
sys.exit(1 if any(r['c_result'] for r in rows) else 0)
