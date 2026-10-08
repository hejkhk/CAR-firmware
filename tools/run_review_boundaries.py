from pathlib import Path
import sys,subprocess,json,struct,os
ROOT=Path(sys.argv[1]).resolve()
OUT=Path(sys.argv[2]).resolve();OUT.mkdir(parents=True,exist_ok=True)
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
rows=[]
def arm(name,project,prefix,body,nobs):
    family='F1' if project=='103arm' else 'F4'
    p=ROOT/project
    incs=[p/'Core/Inc',p/'Core/Src',ROOT/'F407Project/Core/Inc',ROOT/'F407Project/Core/Src',ROOT/'F407Project/TimeSync',
          p/f'Drivers/STM32{family}xx_HAL_Driver/Inc',p/'Drivers/CMSIS/Include',p/f'Drivers/CMSIS/Device/ST/STM32{family}xx/Include',
          ROOT/'F407Project/Middlewares/Third_Party/FreeRTOS/Source/include',
          ROOT/'F407Project/Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',
          ROOT/'F407Project/USB_DEVICE/App',ROOT/'F407Project/USB_DEVICE/Target',
          ROOT/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Core/Inc',
          ROOT/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
    source=OUT/(name+'.c');source.write_text(prefix+body,encoding='utf-8')
    axf=OUT/(name+'.axf')
    cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3' if family=='F1' else '--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB' if family=='F1' else '-DSTM32F407xx',*['-I'+str(x) for x in incs],str(source),'-o',str(axf)]
    cp=subprocess.run(cmd,cwd=OUT,capture_output=True,text=True)
    assert cp.returncode==0,cp.stdout+cp.stderr
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    for a,n in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(a,n)
    with axf.open('rb') as f:
        elf=ELFFile(f)
        for seg in elf.iter_segments():
            if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
        syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
    u.emu_start(syms['main']|1,0x30000000,count=100000000)
    assert u.reg_read(UC_ARM_REG_PC)==0x30000000
    count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little');rc=u.reg_read(UC_ARM_REG_R0)
    observed=list(struct.unpack('<'+'I'*nobs,u.mem_read(syms['observed'],nobs*4)))
    row=dict(test=name,command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,
             input=str(ROOT/project),assertions=count,c_result=rc,observed=observed)
    rows.append(row);print(name,'ASSERTIONS',count,'CORRECTNESS_FAILURES',rc,'OBSERVED',observed,flush=True)
    return row
def prefix(path):return path.read_text(encoding='utf-8-sig').split('int main(void)',1)[0]

node=arm('node_prequery_reply','103arm',prefix(ROOT/'103arm/Tests/node_test.c'),r'''
volatile uint32_t observed[5];
int main(void) {
 CanRx c;unsigned i;
 memset(&c,0,sizeof(c));simulated=1000000;
 waiting=raw_wait=used=expected=reply_len=0;rh=rt=0;debug_mode=1;
 /* A queued complete response predates the NEW query by 1ms. */
 c.id=1;c.us=999000;c.n=8;c.p[0]=0xC5;c.p[1]=1;c.p[2]=0x20;c.p[3]=1;
 for(i=0;i<6;i++)c.p[6]=(uint8_t)(c.p[6]+c.p[i]);c.p[7]=0x5C;
 send_can(1,0x20,simulated);raw_wait=1;raw_seq=17;
 can_receive(&c);
 observed[0]=waiting;observed[1]=reply_len;observed[2]=reply_seq;observed[3]=rh;
 observed[4]=(uint32_t)VW_U64(records[0].p+8);
 CHECK(waiting&&reply_len==0&&rh==0);
 return failures;
}
''',5)

bridge=arm('bridge_late_and_clock','F407Project',prefix(ROOT/'F407Project/Tests/arm_bridge_test.c').replace(
 'static uint64_t simulated;','static uint64_t simulated;\nstatic uint32_t tick_step;').replace(
 'return simulated;','uint64_t now=simulated;simulated+=tick_step;return now;'),r'''
volatile uint32_t observed[6];
int main(void) {
 VW_Message m;
 ArmLink_Init();memset(&status,0,sizeof(status));
 recover=0;tx_busy=0;stop_requested=0;head=tail=0;pending=1;pending_seq=7;started_us=1000000;
 simulated=1104500;next_discover=next_sync=next_poll=next_mode=2000000;
 memset(&m,0,sizeof(m));m.cmd=0xD0;m.seq=7;m.len=16;m.data[1]=1;m.data[2]=1;m.data[3]=6;
 VW_P64(m.data+4,42);VW_P32(m.data+12,7);status.boot_id=42;
 head=VW_Encode(rx_ring,m.cmd,m.seq,m.data,m.len);
 ArmLink_Process();
 observed[0]=status.online;observed[1]=status.timeouts;observed[2]=pending;
 CHECK(!status.online&&status.timeouts==1);
 /* TS-01: parsing updates last_sync_us using a later clock than entry now. */
 memset(&status,0,sizeof(status));memset(&parser,0,sizeof(parser));PpsFit_Reset(&arm_pps);
 status.online=1;status.boot_id=42;status.offset_us=5000;good_sync=2;
 last_sync_us=900000;last_local_sync=905000;recover=0;stop_requested=0;tx_busy=0;
 head=tail=0;simulated=1000100;pending=2;pending_seq=42;started_us=1000000;
 next_discover=next_sync=next_poll=next_mode=2000000;
 {uint8_t p[26];memset(p,0,sizeof(p));p[1]=2;VW_P64(p+2,started_us);
 VW_P64(p+10,1005045);VW_P64(p+18,1005055);head=VW_Encode(rx_ring,0xD0,42,p,26);}
 tick_step=10;ArmLink_Process();tick_step=0;
 observed[3]=(uint32_t)last_sync_us;observed[4]=status.synced;observed[5]=good_sync;
 CHECK(status.synced==1&&good_sync==3);
 return failures;
}
''',6)

imu=arm('imu_link_late_reply','F407Project',prefix(ROOT/'F407Project/Tests/review_tests/gateway_review_test.c'),r'''
volatile uint32_t observed[4];
int main(void) {
 ProtocolMessage m;
 memset(&m,0,sizeof(m));m.cmd=RSP_JY901B;m.seq=7;m.len=12;
 m.payload[1]=SUB_VQF_MOTION;
 g_transaction=TXN_MOTION;g_transaction_seq=7;g_transaction_start_us=1000000;
 simulated_now=1000000+F103_TRANSACTION_TIMEOUT_US+4500;
 g_last_f103_response_us=123;g_diag.f103_request_timeouts=0;
 on_uart_message(&m);
 observed[0]=F103_TRANSACTION_TIMEOUT_US;observed[1]=g_transaction;
 observed[2]=(uint32_t)g_last_f103_response_us;observed[3]=g_diag.f103_request_timeouts;
 CHECK(g_last_f103_response_us==123);
 return failures;
}
''',4)
(OUT/'boundary_evidence.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
print('REVIEW_BOUNDARIES failures',sum(r['c_result'] for r in rows))
sys.exit(1 if any(r['c_result'] for r in rows) else 0)
