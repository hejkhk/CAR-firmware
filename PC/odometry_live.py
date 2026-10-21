"""Validated topic8 consumer and non-motion setup for the recording buttons."""
import math
import struct
import time

from odometry_recording import OdomSample

CAP_ODOMETRY = 0x800
TRACK_M = .23429  # CAR_V4 wheel joint origins: front .23318, rear .23540 metres.
REASONS = {0:'等待四轮实际转速和同步角速度', 1:'融合里程有效', 2:'轮反馈超时',
           3:'IMU角速度缺失/未同步', 4:'测量断段', 5:'接收队列溢出',
           6:'来源重启/手动重置或冲突查询', 7:'同侧轮反馈不一致',
           8:'固件维护已暂停里程计', 9:'尚未开始里程采集',10:'EKF数值故障'}

def configuration(directions, rearm=False):
    if len(directions)!=4 or any(type(v) is not int or v not in (0,1) for v in directions):
        raise ValueError('需要已确认的四轮正向')
    # PD42S1正转/反转与已确认的车体向前DIR对应；安装或驱动方向参数改变后必须重新校验。
    signs = tuple(1 if v==0 else -1 for v in directions)
    return bytes((0x60,1,15,int(bool(rearm))))+struct.pack('<3f4b',TRACK_M,.065,1,*signs)

def decode(payload, connection, expected_boot, offset_us, received_us, now_us):
    p=bytes(payload)
    if len(p)!=96 or p[:2]!=b'\x08\x01' or p[2]&~7 or p[3] not in REASONS or p[64]>15 or any(p[65:68]):
        raise ValueError('融合里程计长度/schema/状态错误')
    boot,epoch,source,device_now=struct.unpack_from('<4Q',p,4)
    values=struct.unpack_from('<7f',p,36)
    if not boot or boot!=expected_boot or not epoch or not math.isfinite(offset_us):
        raise ValueError('融合里程计启动身份/对时无效')
    wheel_values=struct.unpack_from('<4f',p,80)
    if not all(math.isfinite(v) for v in values+wheel_values) or abs(values[2])>math.pi+1e-5 or values[3]<0:
        raise ValueError('融合里程计数值无效')
    if not 0<=now_us-received_us<=250000 or source>device_now:
        raise ValueError('融合里程计接收队列/源时刻无效')
    mapped=int(round(source-offset_us))
    if p[2]&1 and (not source or p[3]!=1 or p[64]!=15 or p[2]&2 or not p[2]&4 or
                   not 0<=now_us-mapped<=250000 or mapped>received_us or device_now-source>250000):
        raise ValueError('融合里程计过期/时钟域或有效标记不一致')
    return OdomSample(connection,boot,epoch,source,mapped,received_us,
                      values[0],values[1],values[2],values[3],bool(p[2]&1),not bool(p[2]&2))

def start(panel):
    app=panel.app
    # Pure widget tests have no physical App/protocol layer; retain their explicitly injected sample API.
    if not hasattr(app,'f407_capabilities'):
        panel.model.start(); return
    if not panel.connection():
        panel.model.status='请先连接F407，再开始记录'; return
    status=app.vehicle.session.status
    if not status or not 0<=time.monotonic()-app.vehicle.session.status_at<=1.5:
        panel.model.status='等待F407新鲜状态，请稍后再开始记录'; return
    versions=getattr(app.vehicle,'versions',None)
    if versions is not None:
        info=versions.info
        if (not versions.connected or info is None or not 0<=versions.clock()-info['at']<=6):
            panel.model.status='等待当前连接的协议信息，请稍后再开始记录，无需重复刷写'; return
        if info.get('f407_compatible') is not True:
            panel.model.status='F407协议尚未兼容，请核对设备协议报告'; return
        if getattr(app,'f407_boot_id',None)!=info['boot']:
            panel.model.status='等待当前F407启动身份与能力信息同步'; return
    if not getattr(app,'f407_protocol_received',False):
        panel.model.status='等待F407协议信息，请稍后再开始记录，无需重复刷写'; return
    if not getattr(app,'f407_protocol_compatible',False):
        panel.model.status='F407协议尚未兼容，请核对设备协议报告'; return
    if not status['caps']&CAP_ODOMETRY or not getattr(app,'f407_capabilities',0)&CAP_ODOMETRY:
        panel.model.status='当前F407未声明在线里程计能力，请更新配套F407固件'; return
    if not getattr(app,'f103_capabilities',0)&CAP_ODOMETRY:
        panel.model.status='103-1缺少精简角速度，请更新配套103-1固件'; return
    # 能力位可能跨节点重启缓存，必须以当前身份/协议兼容状态为准。
    if not getattr(app,'f103_protocol_compatible',False):
        panel.model.status='103-1当前离线或协议未确认，恢复兼容后再开始记录'; return
    drive=app.drive_ui
    if not drive.confirmed.get():
        panel.model.status='请先按原轮向设置确认四轮向前方向'; return
    if panel.model.clear_required:
        panel.model.status='来源已重置，请先清零再开始'; return
    if panel.model.recording or panel.start_pending:return
    panel.start_generation+=1; generation=panel.start_generation; token=panel.connection()
    panel.pending_connection=token
    panel.start_pending=True; panel.model.status='正在准备实际轮反馈采集（不会驱动电机）'
    directions=tuple(v.get() for v in drive.dirs)
    payload=configuration(directions,rearm=not panel.model.have_data)
    def prepared(response,error):
        if generation!=panel.start_generation or token!=panel.connection():return
        # 等ACK期间轮向仍可能变化；即使UI事件漏到，旧符号配置也不能启动记录。
        if not drive.confirmed.get() or tuple(v.get() for v in drive.dirs)!=directions:
            panel.invalidate_configuration();return
        panel.start_pending=False
        if not getattr(app,'f103_protocol_compatible',False):
            panel.model.status='103-1当前离线或协议未确认，本次记录准备已撤销'
        elif error:panel.model.status='里程计准备失败：'+str(error)
        else:panel.model.start()
        panel.refresh()
    try:app.vehicle.session.request(payload,prepared)
    except (ValueError,RuntimeError,OSError) as exc:
        panel.start_pending=False;panel.model.status='里程计准备失败：'+str(exc)

def receive(app,stamp,payload):
    panel=app.drive_ui.recording_panel
    app.f407_check_sync_freshness()
    if not (getattr(app,'f407_capabilities',0)&CAP_ODOMETRY and app.f407_pc_sync_valid):
        if panel.model.recording:panel.model.status='等待F407与PC有效对时'
        return False
    try:
        s=decode(payload,app.serial_open_token,app.f407_boot_id,app.f407_minus_pc_us,
                 stamp,time.perf_counter_ns()//1000)
    except ValueError as exc:
        if panel.model.recording:panel.model.status=str(exc)
        return False
    if not s.valid:
        reason=REASONS[payload[3]]
        # 暂停统计并未暂停固件采集；故障epoch必须锁存，旧ACK也不得再启动。
        if not s.continuous:
            # 同一故障epoch只锁存一次，显式清零后旧快照不得撤销新的rearm。
            identity=(s.boot,s.epoch)
            if getattr(panel,'last_fault_identity',None)!=identity:
                panel.last_fault_identity=identity
                panel.start_generation+=1;panel.start_pending=False
                panel.model.stop(reason+'；数据断段，请清零后重新开始')
                panel.model.clear_required=True
        elif panel.model.recording:
            if panel.model.have_data:panel.model.stop(reason+'；数据断段，请清零后重新开始');panel.model.clear_required=True
            else:panel.model.status=reason
        panel.refresh();return False
    return app.drive_ui.on_odometry_sample(s)
