"""Read-only PPS diagnostics v1. Units are not an absolute-accuracy claim."""
import struct

def decode_pps(p):
    if len(p)!=64 or p[:3]!=bytes([0,4,1]) or p[3]>2:
        raise ValueError("长度、版本或同步源错误")
    tx,rx,accepted,rejected,rate,residual,age=struct.unpack_from("<4I2iI",p,4)
    master,local,tx_faults,rx_faults,boot=struct.unpack_from("<QQIIQ",p,32)
    if p[3]==2 and (age>=2500000 or not master or not local or not boot):
        raise ValueError("硬件锁定与有效期/时间戳不一致")
    return dict(source=p[3],tx=tx,rx=rx,accepted=accepted,rejected=rejected,
                rate_ppb=rate,residual_us=residual,age_us=age,master_us=master,
                local_us=local,tx_faults=tx_faults,rx_faults=rx_faults,boot_id=boot)

def format_pps(d):
    name=("未同步","串口对时（PPS未锁定）","PPS硬件同步已锁定")[d["source"]]
    age="--" if d["age_us"]==0xffffffff else f'{d["age_us"]/1000:.1f}ms'
    return (f'PPS：{name}　收/发序号={d["rx"]}/{d["tx"]}　有效样本年龄={age}\n'
            f'频率校正={d["rate_ppb"]/1000:+.3f}ppm　预测残差={d["residual_us"]:+d}us（非绝对精度）　'
            f'接受/拒绝={d["accepted"]}/{d["rejected"]}　输出/捕获异常={d["tx_faults"]}/{d["rx_faults"]}')
