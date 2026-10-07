"""Read-only six-motor records. Timestamps describe completed CAN reception,
not the motor's internal simultaneous sampling instant."""
from collections import defaultdict
import struct
from motor_official_ui import MotorOfficialUI, RESPONSE_DATA_LENGTHS, FUNCTION_NAMES, ERROR_NAMES, RUN_STATES

READ_FUNCTIONS = tuple(range(0x20, 0x33)) + (0x94, 0x96)

class Value:
    def __init__(self): self.value = None
    def set(self, value): self.value = value

class Collector:
    def __init__(self): self.fields, self.values, self.messages = {}, defaultdict(Value), []
    def _setout(self, name, value): self.fields[name] = value
    def append(self, message): self.messages.append(message)

def decode_record(p):
    if len(p)<58 or p[0:2]!=b'\x06\x01' or p[2]>2 or not 1<=p[4]<=6:
        raise ValueError('机械臂电机记录头错误')
    n=p[3]; raw=p[52:]; fn=p[5]
    if not 6<=n<=64 or len(raw)!=n or raw[:3]!=bytes([0xC5,p[4],fn]) or raw[-1]!=0x5C or sum(raw[:-2])&255!=raw[-2]:
        raise ValueError('机械臂电机记录长度/校验错误')
    if fn not in READ_FUNCTIONS and fn!=0x6F: raise ValueError('非采集功能')
    success=raw[3]==1
    if n!=(RESPONSE_DATA_LENGTHS[fn]+5 if success else 6): raise ValueError('电机响应精确长度错误')
    boot,local,mapped,received=struct.unpack_from('<4Q',p,12)
    if not boot or p[2] and (not mapped or mapped>received): raise ValueError('电机记录时钟字段错误')
    c=Collector()
    if success:
        MotorOfficialUI._decode(c,fn,raw[3:-2])
        if fn==0x31:c.fields['run_state']=RUN_STATES.get(raw[43],str(raw[43]))
    fields=dict(c.fields)
    fields.update({k:v.value for k,v in c.values.items()})
    if c.messages:fields['additional']=c.messages
    return dict(topic=6,node=p[4],function=fn,function_name=FUNCTION_NAMES.get(fn,hex(fn)),
                sequence=struct.unpack_from('<I',p,8)[0],boot_id=boot,local_us=local,sample_us=mapped,
                received_us=received,synced=bool(p[2]),clock_source=('未同步','UART','PPS')[p[2]],
                can_id=struct.unpack_from('<I',p,44)[0],node_drops=struct.unpack_from('<I',p,48)[0],
                result=ERROR_NAMES.get(raw[3],hex(raw[3])),success=success,fields=fields,raw_hex=raw.hex(' '),
                timestamp_kind='103-2完成CAN回复接收时刻；非电机内部采样时刻')

def decode_diagnostics(p):
    if len(p)!=46 or p[:3]!=b'\0\x27\x01' or p[3]>2:raise ValueError('机械臂诊断长度/版本错误')
    a,r,rate,residual,drops,errors,timeouts,node_drops=struct.unpack_from('<IIiiIIII',p,6)
    return dict(clock_source=('未同步','UART','PPS')[p[3]],fresh_mask=p[4],pps_accepted=a,pps_rejected=r,
                rate_ppb=rate,residual_us=residual,gateway_drops=drops,node_errors=errors,
                node_timeouts=timeouts,node_drops=node_drops,home_inputs=p[38],debug=p[39],
                configured=bool(p[40]),version=struct.unpack_from('<I',p,42)[0])

def diagnostic_deadline(rx_us, now_us):
    """A queued diagnostic never extends its receive-time lifetime."""
    return rx_us+1_000_000 if 0 <= now_us-rx_us <= 250_000 else 0
