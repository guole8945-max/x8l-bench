"""模拟飞控：MAVLink 用 pymavlink 独立编解码；电机测试的规则照抄用户固件 x8l/diag-isr-fault 的
Commander::handleCommandActuatorTest（解锁拒绝、0=释放、上限 3 秒）和 ActuatorTest（共用一个到期时间）。"""
import os, struct, time
os.environ['MAVLINK20'] = '1'
from pymavlink.dialects.v20 import common as mv
from pymavlink.generator.mavcrc import x25crc

class FC:
    def __init__(s, **o):
        s.o = dict(armed=False, online=15, volt=24.5, dead=[], cross={}, deny=False, mute=False); s.o.update(o)
        s.mav = mv.MAVLink(None, 1, 1); s.rx = mv.MAVLink(None); s.rx.robust_parsing = True
        s.val, s.until, s.rpm = {}, 0, [0.] * 4; s.cmds, s.hist, s.last, s.launched = [], [], time.time(), False; s.t1 = s.t2 = 0; s.out = b''
    def raw(s, i, p, extra):
        p = p.rstrip(b'\0') or b'\0'; h = struct.pack('<BBBBBBHB', len(p), 0, 0, s.mav.seq, 1, 1, i & 65535, 0); s.mav.seq = (s.mav.seq + 1) & 255
        c = x25crc(h + p); c.accumulate(bytes([extra])); return b'\xfd' + h + p + struct.pack('<H', c.crc)
    def send(s, m): s.out += m.pack(s.mav)
    def feed(s, b):
        for m in s.rx.parse_buffer(b) or []:
            t = m.get_type()
            if t == 'HEARTBEAT': s.launched = True           # 真飞控也是收到心跳才启动 USB 上的 MAVLink
            elif t == 'PARAM_REQUEST_READ':
                assert m.target_component == 1                # 绝不向电调（21-24）读写参数
                v = {'COM_MOT_TEST_EN': 1, 'THR_MDL_FAC': 0., 'UAVCAN_EC_MIN1': 700, 'UAVCAN_EC_MAX1': 7500, 'UAVCAN_PUB_ARM': 0}[m.param_id]
                f = isinstance(v, float); s.send(mv.MAVLink_param_value_message(m.param_id.encode(), v if f else struct.unpack('<f', struct.pack('<i', v))[0], 9 if f else 6, 900, 65535))
            elif t == 'COMMAND_LONG': s.cmd(m)
            else: raise AssertionError('网页发了不该发的消息 ' + t)
    def cmd(s, m):
        assert m.command in (310, 512), '网页发了不该发的命令 %d' % m.command
        if m.command == 512: return s.send(mv.MAVLink_autopilot_version_message(0, 0, 0, 0, 0, [0xae, 0x31, 0x44, 0xca, 0x23, 0x99, 0, 0][::1], [0] * 8, [0] * 8, 0, 0, 0))
        n = int(m.param5 + .5); now = time.time(); s.cmds.append((now, n, m.param1, m.param2))
        ok = not s.o['armed'] and not s.o['deny'] and 1 <= n <= 4
        if ok:
            if m.param2 * 1000 + .5 < 1: s.val.pop(n, None)
            else: s.val[n] = m.param1; s.until = now + min(m.param2, 3)
        s.send(mv.MAVLink_command_ack_message(310, 0 if ok else 2))
    def step(s):
        now = time.time(); dt = now - s.last; s.last = now
        if now > s.until or s.o['armed']: s.val = {}
        for k in range(4):
            on = k + 1 in s.val and k + 1 not in s.o['dead']; on = on or s.o['cross'].get(k + 1) in s.val
            v = next((x for x in s.val.values()), 0); tgt = 700 + v * 6800 if on else 0
            s.rpm[k] += (tgt - s.rpm[k]) * min(1, dt * (6 if on else 3))
        s.hist.append((now, dict(s.val), list(s.rpm)))
        if s.launched and not s.o['mute']:
            if now - s.t1 > 1: s.t1 = now; s.send(mv.MAVLink_heartbeat_message(2, 12, 0x51 | (128 if s.o['armed'] else 0), 0, 3, 3))
            if now - s.t2 > .1:
                s.t2 = now; r = [int(x) for x in s.rpm]
                s.out += s.raw(291, struct.pack('<Q4i4f4fB', int(now * 1e6), *r, *[s.o['volt']] * 4, *[.5 if x > 100 else float('nan') for x in r], 0), 10)
                s.out += s.raw(290, struct.pack('<Q4IH4H4hBBBB', int(now * 1e6), 0, 0, 0, 0, 1, 0, 0, 0, 0, *[3500] * 4, 0, 4, 4, s.o['online']), 251)
                s.out += s.raw(30, os.urandom(28), 39)        # 网页不认识的消息，要能跳过
        b, s.out = s.out, b''; return b
