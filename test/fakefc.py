"""模拟飞控：MAVLink 用 pymavlink 独立编解码；电机测试的规则照抄用户固件 x8l/diag-isr-fault 的
Commander::handleCommandActuatorTest（解锁拒绝、0=释放、上限 3 秒）和 ActuatorTest（共用一个到期时间）。"""
import os, struct, time
os.environ['MAVLINK20'] = '1'
from pymavlink.dialects.v20 import common as mv
from pymavlink.generator.mavcrc import x25crc

class FC:
    def __init__(s, **o):
        s.o = dict(armed=False, online=15, volt=24.5, ec=(700, 7500), fac=0., esc=None, dead=[], cross={}, deny=False, mute=False, mode=7, thr=0., rc=True, gps=True, badgps=False, pubarm=0, brake=(456, 12, 'stopped'), nobrake=[], stuck=[], shell=True, props=[], crash=0, reboot=0, guard=True, ver='9923ca44'); s.o.update(o)
        s.mav = mv.MAVLink(None, 1, 1); s.rx = mv.MAVLink(None); s.rx.robust_parsing = True
        s.val, s.until, s.rpm = {}, 0, [0.] * 4; s.cmds, s.hist, s.last, s.launched = [], [], time.time(), False; s.on = [0] * 4; s.t1 = s.t2 = 0; s.out = b''; s.counted = {}; s.gpscfg = 201; s.cons = ['boot line %d' % k for k in range(30)]; s.sh = s.shout = ''; s.shopen = False; s.was = False; s.ta = 0; s.flown = False; s.t3 = s.t4 = 0; s.writes = []; s.frames = 100000; s.cmdlog = []; s.nsh = False; s.line = b''; s.hold = 0; s.holdn = 0; s.plugs = 0; s.heldpull = s.kept = 0; s.files = ['fault_2026_12_31_14_03_33.log']; s.boot = time.time() - 600; s.term = b''
    def raw(s, i, p, extra):
        p = p.rstrip(b'\0') or b'\0'; h = struct.pack('<BBBBBBHB', len(p), 0, 0, s.mav.seq, 1, 1, i & 65535, 0); s.mav.seq = (s.mav.seq + 1) & 255
        c = x25crc(h + p); c.accumulate(bytes([extra])); return b'\xfd' + h + p + struct.pack('<H', c.crc)
    def send(s, m): s.out += m.pack(s.mav)
    def unplug(s):                                            # 拔 USB；照新固件的保护写日志
        s.plugs += 1; s.out = b''; s.shout = ''; s.shopen = False
        if s.nsh and s.hold:
            s.heldpull += 1
            s.kept += bool(s.o['guard'])
        if s.o['crash'] == s.plugs: s.files.append('fault_2027_01_02_16_00_00.log')
        if s.plugs in (s.o['crash'], s.o['reboot']): s.boot = time.time()
        s.launched = s.nsh = False; s.hold = 0; s.term = s.line = b''; s.rx = mv.MAVLink(None); s.rx.robust_parsing = True
    def text(s, c):                                           # 只读命令的回答
        if c == 'cat /proc/uptime': s.cmdlog.append(c); return '%10.2f\r\n' % (time.time() - s.boot)
        if c == 'hardfault_log timers':
            assert s.o['ver'] == '511344ea', '只有诊断版才有这条命令'; s.cmdlog.append(c)
            return 'timer check, DIAGNOSTIC BUILD, bench without props only\r\nactive 27 (max 31), list checks 12345, list ok\r\nlast second: 900 timer calls, 500 checks, 99 cycles in total, longest ever 9 cycles\r\nUSB unplugged while still open: %d times, longest wait 38 s\r\n' % s.kept
        assert c in ('ls /fs/microsd', 'free', 'dmesg') or c.startswith('cat /fs/microsd/fault_'), '发了不该发的命令 ' + c; s.cmdlog.append(c)
        return {'l': '/fs/microsd:\n params\n log/\n ' + '\n '.join(s.files), 'f': '                   total       used       free    largest  nused  nfree\n        Umem:     373744     300000      58000      43000    900     30', 'd': '\n'.join(s.cons)[-1500:], 'c': 'HARD FAULT r0: 0 bfar: 0'}[c[0]].replace('\n', '\r\n') + '\r\n'
    def feednsh(s, b):
        for x in b:
            assert not s.hold, 'sleep 时不该再发东西'
            if x != 13: s.line += bytes([x]); continue
            c, s.line = s.line.decode(), b''; s.term += c.encode() + b'\r\n'
            if c == 'sleep 40': s.hold = time.time() + 3; s.holdn += 1; continue      # 真的 40 秒，这里缩短，好测到重发
            if c and c != 'exit': s.term += s.text(c).encode()
            s.term += b'nsh> \x1b[K'
    def feed(s, b):
        if not s.launched and not s.nsh and b'\r\r\r' in b: s.nsh = True; s.term += b'\r\nnsh> '; return
        if s.nsh: assert b[0] != 0xfd, '命令行方式发了心跳'; return s.feednsh(b)
        for m in s.rx.parse_buffer(b) or []:
            t = m.get_type()
            if t == 'HEARTBEAT': s.launched = True           # 真飞控也是收到心跳才启动 USB 上的 MAVLink
            elif t == 'PARAM_REQUEST_READ':
                if m.target_component != 1: raise AssertionError('按名字读电调参数会让飞控卡住，要用 PARAM_REQUEST_LIST')
                v = dict({'COM_MOT_TEST_EN': 1, 'THR_MDL_FAC': float(s.o['fac']), 'UAVCAN_PUB_ARM': s.o['pubarm'], 'COM_DISARM_PRFLT': 10., 'MPC_MANTHR_MIN': .08, 'MPC_THR_HOVER': .5, 'MPC_THR_MAX': 1., 'MPC_THR_CURVE': 0, 'GPS_1_CONFIG': s.gpscfg}, **{'UAVCAN_EC_M%s%d' % (a, k): s.o['ec'][a == 'AX'] for a in ('IN', 'AX') for k in (1, 2, 3, 4)})[m.param_id]
                f = isinstance(v, float); s.send(mv.MAVLink_param_value_message(m.param_id.encode(), v if f else struct.unpack('<f', struct.pack('<i', v))[0], 9 if f else 6, 900, 65535))
            elif t == 'PARAM_REQUEST_LIST':                   # 电调参数。照抄 uavcan_main.cpp：第一次只数个数，不应答
                n = m.target_component; assert s.o['ec'][1] > 8000 and 21 <= n <= 24
                if s.o['esc'] and n in s.counted and time.time() > s.counted[n]:
                    q = mv.MAVLink(None, 1, n)
                    for k, (a, v) in enumerate((('ESC_POSITION', n - 20), ('TILT_SERIAL', 1), ('MOT_RPM_MIN', s.o['esc'][0]), ('MOT_RPM_MAX', s.o['esc'][1]), ('DISARM_BRAKE', 1), ('BRAKE_TIME_MS', 500))):
                        s.out += mv.MAVLink_param_value_message(a.encode(), struct.unpack('<f', struct.pack('<i', v))[0], 6, 13, k).pack(q)
                elif s.o['esc']: s.counted.setdefault(n, time.time() + .3)
            elif t == 'COMMAND_LONG': s.cmd(m)
            elif t == 'PARAM_SET':                            # 网页唯一能写的参数，只在上锁时写
                v = struct.unpack('<i', struct.pack('<f', m.param_value))[0]
                assert m.param_id == 'GPS_1_CONFIG' and v in (0, 201) and m.param_type == 6 and m.target_component == 1 and not s.o['armed'], '写了不该写的参数'
                s.gpscfg = v; s.writes.append(v); s.send(mv.MAVLink_param_value_message(b'GPS_1_CONFIG', m.param_value, 6, 900, 5))
            elif t == 'SERIAL_CONTROL': s.shell(m)
            else: raise AssertionError('网页发了不该发的消息 ' + t)
    def shell(s, m):
        assert m.device == 10; x = bytes(m.data[:m.count]).decode()
        if not m.flags & 2: s.shopen = False; s.sh = ''; return
        assert not s.o['armed'], '解锁时用了控制台'
        if not s.shopen: s.shopen = True; s.shout += '\r\nNuttShell (NSH) NuttX-11.0.0\r\nnsh> \x1b[K'
        s.sh += x
        while '\n' in s.sh:
            c, s.sh = s.sh.split('\n', 1); s.shout += c + '\r\n'
            if c in ('ls /fs/microsd', 'free', 'hardfault_log timers') or c.startswith('cat'): s.shout += s.text(c) + 'nsh> \x1b[K'; continue
            if c: assert c in ('dmesg', 'uavcan status'), '发了不该发的命令 ' + c; s.cmdlog.append(c)
            if c and not s.o['shell']: s.shout += 'nsh: %s: command not found\r\n' % c
            elif c == 'dmesg': s.shout += ('\n'.join(s.cons)[-1500:] + '\n').replace('\n', '\r\n')
            elif c: s.frames += 50000; s.shout += ('UAVCAN node status:\n\tInternal failures: 0\n\tTransfer errors:   3\n\nCAN1 status:\n\tHW errors: %d\n\tIO errors: 0\n\tRX frames: %d\n\tTX frames: 1000\nCAN2 status:\n\tHW errors: 999999\n\tRX frames: 0\n\nOnline nodes (Node ID, Health, Mode):\n' % (s.frames // 1000, s.frames) + ''.join('\t %d OK         OPERAT    \n' % n for n in (21, 22, 23, 24))).replace('\n', '\r\n')
            s.shout += 'nsh> \x1b[K'
    def arming(s, now):                                     # 解锁后自己怠速；10 秒不推油门自动上锁；上锁后电调各写一条刹车记录
        a = s.o['armed']
        if a and not s.was: s.ta = now; s.flown = False
        if a and s.o['thr'] > 10: s.flown = True
        if a and not s.flown and now - s.ta > 10: a = s.o['armed'] = False
        if s.was and not a:
            s.val = {}
            for n in (21, 22, 23, 24):
                if n - 20 not in s.o['nobrake']: s.cons.append('INFO  [uavcan:%d:esc] brake %d ms %d A %s' % ((n,) + (s.o['brake'][0] + n, *s.o['brake'][1:])))
            s.cons.append('INFO  [commander] Disarmed by RC')
        s.was = a
    def cmd(s, m):
        if m.command == 400:
            assert m.param1 == 0 and round(m.param2) == 21196, '网页绝不能解锁'; s.cmds.append((time.time(), 400, 0, 0)); s.o['armed'] = False
            return s.send(mv.MAVLink_command_ack_message(400, 0))
        assert m.command in (310, 512), '网页发了不该发的命令 %d' % m.command
        if m.command == 512: return s.send(mv.MAVLink_autopilot_version_message(0, 0, 0, 0, 0, list(bytes.fromhex(s.o['ver'] + '80010200')[::-1]) if s.o['ver'] != '9923ca44' else [0xae, 0x31, 0x44, 0xca, 0x23, 0x99, 0, 0], [0] * 8, [0] * 8, 0, 0, 0))
        n = int(m.param5 + .5); now = time.time(); s.cmds.append((now, n, m.param1, m.param2))
        ok = not s.o['armed'] and not s.o['deny'] and 1 <= n <= 4
        if ok:
            if m.param2 * 1000 + .5 < 1: s.val.pop(n, None)
            else:
                if n not in s.val: s.on[n - 1] = now
                s.val[n] = m.param1; s.until = now + min(m.param2, 3)
        s.send(mv.MAVLink_command_ack_message(310, 0 if ok else 2))
    def target(s, v):                                     # 油门 -> 转速，和真飞控、真电调同样的公式
        f = s.o['fac']; x = ((1 - f) ** 2 / (4 * f * f) + v / f) ** .5 - (1 - f) / (2 * f) if f else v
        lo, hi = s.o['ec']; out = int(lo + x * (hi - lo)); a, b = s.o['esc'] or (0, 0)
        return a + (out - 1) * (b - a) / 8190 if s.o['esc'] else out
    def step(s):
        now = time.time(); dt = now - s.last; s.last = now; s.arming(now)
        if now > s.until or s.o['armed']: s.val = {}
        for k in range(4):
            on = k + 1 in s.val and k + 1 not in s.o['dead'] and now - s.on[k] > .4; on = on or s.o['cross'].get(k + 1) in s.val
            v = next((x for x in s.val.values()), 0); tgt = s.target(v) if on else 0
            if s.o['armed'] and k + 1 not in s.o['stuck']: tgt = ((s.o['esc'] or [700])[0] + 544) * (.98, 1.06, 1., .93)[k] + s.o['thr'] * (40 + 10 * k)   # 油门收到底仍有 8%; on = True
            elif not on and s.rpm[k] and s.o['esc']: s.rpm[k] = 0       # 油门归零，电调立刻报 0 转
            s.rpm[k] += (tgt - s.rpm[k]) * min(1, dt * (6 if on else 3))
        s.hist.append((now, dict(s.val), list(s.rpm)))
        if s.launched and not s.o['mute']:
            if now - s.t1 > 1: s.t1 = now; s.send(mv.MAVLink_heartbeat_message(2, 12, 0x51 | (128 if s.o['armed'] else 0), s.o['mode'] << 16, 3, 3))
            if now - s.t3 > .2:
                s.t3 = now
                if s.o['rc']: s.send(mv.MAVLink_manual_control_message(1, 0, 0, int(s.o['thr'] * 20 - 1000), 0, 0))
                if s.o['gps']: s.send(mv.MAVLink_gps_raw_int_message(0, 1, 0, 0, 0, 0, 0, 0, 0, 2))
            if s.o['badgps'] and s.o['gps'] and now - s.t4 > 4: s.t4 = now; s.send(mv.MAVLink_statustext_message(4, b'Preflight Fail: vertical velocity unstable'))
            while s.shout: s.send(mv.MAVLink_serial_control_message(10, 1, 0, 0, len(s.shout[:70]), list(s.shout[:70].encode().ljust(70, b'\0')))); s.shout = s.shout[70:]
            if now - s.t2 > .1:
                s.t2 = now; r = [int(x) for x in s.rpm]
                r = [1123 if k + 1 in s.val and now - s.on[k] < .25 else x for k, x in enumerate(r)]     # 真电调起步前会误报两次
                s.out += s.raw(291, struct.pack('<Q4i4f4fB', int((now - s.boot) * 1e6), *r, *[s.o['volt']] * 4, *[1.9e-5 * x + (k + 1 in s.o['props']) * 4.2e-7 * (x / 9.549) ** 3 / .9 / 23.4 if x > 100 else float('nan') for k, x in enumerate(r)], 0), 10)
                s.out += s.raw(290, struct.pack('<Q4IH4H4hBBBB', int(now * 1e6), 0, 0, 0, 0, 1, 0, 0, 0, 0, *[0] * 4, 0, 4, 4, s.o['online']), 251)
                s.out += s.raw(30, os.urandom(28), 39)        # 网页不认识的消息，要能跳过
        if s.nsh:
            if s.hold and now > s.hold: s.hold = 0; s.term += b'\r\nnsh> \x1b[K'
            b, s.term = s.term, b''; return b
        b, s.out = s.out, b''; return b
