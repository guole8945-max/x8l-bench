"""用法：python3 test/test_page.py [用例…]   需要 pip install playwright pymavlink 和 google-chrome"""
import asyncio, base64, http.server, os, shutil, sys, tempfile, threading, time, traceback
from playwright.async_api import async_playwright
from fakefc import FC
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs')
MOCK = """(()=>{let c=null,p,L={};const un=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0));
window.__rx=s=>{try{c&&c.enqueue(un(s))}catch{}};window.__gone=()=>{const x=c;c=null;window.__dead=1;L.disconnect&&L.disconnect({target:p});try{x&&x.error(new DOMException('lost','NetworkError'))}catch{}};
p={getInfo:()=>({usbVendorId:0x26ac,usbProductId:0x32}),async open(){if(window.__busy)throw new DOMException('busy','NetworkError');if(c)throw new DOMException('open','InvalidStateError');window.__dead=0;
p.readable=new ReadableStream({start(x){c=x},cancel(){c=null}});p.writable=new WritableStream({async write(b){if(window.__dead)throw new DOMException('lost','NetworkError');await window.__tx(btoa(String.fromCharCode(...b)))}})},async close(){c=null}};
Object.defineProperty(navigator,'serial',{value:{getPorts:async()=>window.__granted&&!window.__out?[p]:[],requestPort:async()=>{if(window.__nopick)throw new DOMException('x','NotFoundError');window.__granted=1;return p},addEventListener:(k,f)=>{L[k]=f}}})})()"""
URL = 'file://' + os.path.realpath(ROOT) + '/index.html'

class S:                                                      # 一个用例：一个网页 + 一个模拟飞控
    def __init__(s, br, test='1', url=None, **o): s.br, s.fc, s.o, s.o2, s.url = br, FC(**o), o, test, url or URL
    async def __aenter__(s):
        s.cx = await s.br.new_context(accept_downloads=True); s.p = await s.cx.new_page(); s.errs = []
        s.p.on('pageerror', lambda e: s.errs.append(str(e))); s.p.on('console', lambda m: m.type == 'error' and s.errs.append(m.text))
        await s.p.expose_function('__tx', lambda b: s.fc.feed(base64.b64decode(b))); await s.p.add_init_script(MOCK); await s.p.goto(s.url); await s.see('选一个测试')
        s.q = []; s.task = [asyncio.create_task(x) for x in (s.clock(), s.pump())]; await s.menu(s.o2); return s
    async def clock(s):
        while True: s.q.append(s.fc.step()); await asyncio.sleep(.01)
    async def pump(s):
        while True:
            b = b''.join(s.q); s.q = []
            if b:
                try: await s.p.evaluate('b=>window.__rx&&__rx(b)', base64.b64encode(b).decode())
                except Exception: pass
            await asyncio.sleep(.02)
    async def __aexit__(s, *a):
        [t.cancel() for t in s.task]; await s.cx.close()
        if not a[0]: assert not s.errs, s.errs
    async def see(s, t, to=20):
        try: await s.p.wait_for_function("t=>document.getElementById('title').textContent.includes(t)", arg=t, timeout=to * 1000)
        except Exception: raise AssertionError('等“%s”，实际是“%s”%s' % (t, await s.p.inner_text('#title'), s.errs))
        await asyncio.sleep(.4)
    async def menu(s, k='1'): await s.see('选一个测试'); await s.key(k); await s.see('请先看完')
    async def key(s, k): await s.p.keyboard.press(k)
    async def go(s, only=None):                               # 走到最后确认
        if only is not None:
            for v in ('1', '2', '3', '4', 'all'):
                if v not in only: await s.p.uncheck('#opt input[value="%s"]' % v)
        await asyncio.sleep(.4); await s.key('Enter'); await s.see('最后确认'); assert not s.fc.cmds
    async def spin(s, only): await s.go(only); await s.key('Enter'); await s.see('正在转'); await asyncio.sleep(1.2); assert s.fc.val, '电机没有转'
    async def stopped(s, t0, lim): 
        while s.fc.val and time.time() - t0 < 5: await asyncio.sleep(.01)
        d = time.time() - t0; assert d < lim, '停得太慢 %.2f 秒' % d; n = len([c for c in s.fc.cmds if c[3] > 0]); await asyncio.sleep(1); assert not s.fc.val and n == len([c for c in s.fc.cmds if c[3] > 0]), '停了以后又发转动'; return '%.2f 秒停' % d

async def full(b):
    async with S(b) as s:
        await s.go(); await s.key('Enter'); order = ['顺时针', '逆时针', '顺时针', '逆时针']
        for i, d in enumerate(order): await s.see('看，是' + d, 40); assert i + 1 in {c[1] for c in s.fc.cmds if c[3]}; await s.key('Enter')
        await s.see('四个都转得正常吗', 50); await s.p.screenshot(path='/tmp/shot_ask.png', full_page=True); await s.key('Enter'); await s.see('测试结束'); await s.p.screenshot(path='/tmp/shot_end.png', full_page=True)
        async with s.p.expect_download() as d: await s.key('s')
        f = await (await d.value).path(); t = open(f, encoding='utf-8').read(); open('/tmp/report.txt', 'w').write(t)
        assert t.count('你的判断 正常') == 5 and '稳定 1499' in t and '约 0.1 秒' not in t and '约 0.0 秒' not in t and '目标 1500' in t and '固件' in t
        run = [c for c in s.fc.cmds if c[3] > 0]; assert all(abs(c[2] - 800 / 6800) < 1e-6 and .69 < c[3] < .71 for c in run)
        part = [h for h in s.fc.hist if len(h[1]) in (2, 3)]    # 四条指令逐条到达，中间态只能是一瞬间
        ms = sum(1 for _ in part) * 10; assert ms < 150, '只有两三个电机在转的时间 %d 毫秒' % ms; return '%d 条指令，四个电机先后相差不到 %d 毫秒' % (len(run), ms + 10)
async def space(b):
    async with S(b) as s:
        await s.spin('1'); await s.p.screenshot(path='/tmp/shot_run.png', full_page=True)
        for k in ('Escape', 'Enter', 'Delete', 'r'): await s.key(k)
        await asyncio.sleep(.5); assert s.fc.val, 'Esc/回车不该停电机'
        t = time.time(); await s.key('Space'); r = await s.stopped(t, .15); await s.see('已停止：你按了空格'); await s.key('Space'); await s.key('Space'); await s.see('已停止'); await s.key('Escape'); await s.see('测试结束'); await s.key('Delete'); await s.see('没有上传'); return r
async def button(b):
    async with S(b) as s: await s.spin(['all']); t = time.time(); await s.p.click('#stop'); r = await s.stopped(t, .3); await s.see('你按了停止按钮'); return r
async def hidden(b):
    async with S(b) as s: await s.spin('1'); t = time.time(); await s.p.evaluate("Object.defineProperty(document,'hidden',{value:true,configurable:true});document.dispatchEvent(new Event('visibilitychange'))"); r = await s.stopped(t, .2); await s.see('切到后台'); return r
async def blur(b):
    async with S(b) as s: await s.spin('1'); t = time.time(); await s.p.evaluate("dispatchEvent(new Event('blur'))"); r = await s.stopped(t, .2); await s.see('别的窗口'); return r
async def crash(b):                                           # 网页整个死掉，一条停止指令都发不出：靠飞控超时
    async with S(b) as s: 
        await s.spin(['all']); t = time.time(); s.fc.feed = lambda x: None; r = await s.stopped(t, .8); await s.p.close(); return r
async def frozen(b):                                          # 网页卡死 3 秒
    async with S(b) as s: await s.spin('1'); t = time.time(); e = asyncio.create_task(s.p.evaluate("()=>{const t=Date.now();while(Date.now()-t<3000);}")); r = await s.stopped(t, .9); await e; return r
async def unplug(b):
    async with S(b) as s:
        await s.spin('1'); t = time.time(); await s.p.evaluate('__gone()'); r = await s.stopped(t, .8); await s.see('USB 断开'); await s.key('Enter'); await s.see('看，是顺时针', 40); return r + '，插回后能重做'
async def rpm(b):                                            # 目标转速换算：不同参数下，实际转速都要等于目标
    out = []
    for o, t in ((dict(), 1000), (dict(fac=.3), 2000), (dict(ec=(1, 8191), esc=(700, 7500)), 1500), (dict(ec=(1, 8191), esc=(600, 7500)), 1000)):
        async with S(b, **o) as s:
            await s.p.check('#opt input[value="%d"]' % t); await s.spin('1'); await asyncio.sleep(.8); assert abs(s.fc.rpm[0] - t) < 8, (o, t, s.fc.rpm[0]); assert abs(int(await s.p.inner_text('#ac1')) - t) < 9 and '目标 %d 转' % t in await s.p.inner_text('#ref'); out.append(round(s.fc.rpm[0]))
            if t == 2000: await s.p.screenshot(path='/tmp/shot_dial.png'); x = await s.p.inner_text('#el1'); assert '0.04 A' in x and '无数据' in x
    return out
async def rpmbad(b):                                         # 换算不了或超过油门上限：不转
    async with S(b, ec=(1, 8191)) as s: await asyncio.sleep(.4); await s.key('Enter'); await s.see('没有读到电调的转速范围', 30); assert not s.fc.cmds
    async with S(b, ec=(1, 8191), esc=(600, 7500)) as s: await s.p.check('#opt input[value="2000"]'); await asyncio.sleep(.4); await s.p.evaluate("document.activeElement.blur()"); await s.key('Enter'); await s.see('这个转速不能测'); assert not s.fc.cmds
    async with S(b, ec=(1000, 7500)) as s: await s.spin('1'); await s.see('看，是顺时针'); assert '超过 5%' not in await s.p.inner_text('#body')
# ---- 解锁怠速和刹车 ----
def BK(b, **o): return S(b, test='2', **dict(dict(ec=(1, 8191), esc=(700, 7500), pubarm=1), **o))
async def begin(s): await s.key('Enter'); await s.see('最后确认', 30); assert not s.fc.cmdlog; await s.key('Enter'); await s.see('轮：切到增稳模式', 20)
async def fly(s, shot=''):                                   # 你拿着遥控器做的动作
    o = s.fc.o; o['armed'] = True; await s.see('看怠速'); await s.see('推油门到绿色区域'); o['thr'] = 33.; await asyncio.sleep(1)
    b = await s.p.evaluate("[1,2].map(m=>+document.getElementById('bug'+m).getAttribute('transform').match(/-?[\\d.]+/)[0])"); assert abs(b[0] - 28.3) < 1 and abs(b[0] + b[1]) < .5, b      # 油门杆 33%：目标约 3150 转，90° 是 10000 转
    if shot: await s.p.screenshot(path=shot, full_page=True)
    await s.see('油门收到底'); o['thr'] = 0.; await s.see('上锁，看电机怎么停'); await asyncio.sleep(.5); o['armed'] = False
async def brake(b):
    async with BK(b) as s:
        await s.p.screenshot(path='/tmp/shot_intro.png', full_page=True); await begin(s); await fly(s, '/tmp/shot_thr.png'); await s.see('第 1 轮完成', 20); await s.see('第 2 轮：切到增稳模式'); await fly(s); await s.see('刹车的手感', 20)
        await s.p.screenshot(path='/tmp/shot_feel.png', full_page=True); await s.key('2'); await s.see('怠速稳不稳'); await s.key('Enter'); await s.see('测试结束', 20); q = await s.p.inner_text('#body'); assert '自动判断：正常' in q, q
        await s.p.click('#note'); await s.p.keyboard.type('刹车有嗒嗒声 1'); await s.key('Enter'); await s.key('Delete'); await s.p.keyboard.type('$& s'); await asyncio.sleep(.4); assert '上传日志吗' in await s.p.inner_text('#title'); await s.p.screenshot(path='/tmp/shot_note.png', full_page=True); await s.key('Escape')
        async with s.p.expect_download() as d: await s.key('s')
        dl = await d.value; t = open(await dl.path(), encoding='utf-8').read(); open('/tmp/brake.txt', 'w').write(t); assert dl.suggested_filename.startswith('web_brake_20')
        assert t.count('ms 12 A stopped') >= 8 and '刹车 1：477 ms 12 A stopped\n' in t and '怠速 1=1219' in t.replace('=1218', '=1219') and '没有发现桨' in t and '刹车有嗒嗒声' in t and t.index('用户评价') < t.index('=== 结果') and not s.fc.cmds and not s.fc.writes and s.fc.cmdlog.count('uavcan status') == 2, s.fc.cmdlog
async def brakebad(b):                                       # 一个电机没停稳，一个没有记录
    async with BK(b, brake=(1900, 19, 'time limit'), nobrake=[3]) as s:
        await begin(s); await fly(s); await s.see('第 2 轮：切到', 40); await fly(s); await s.see('刹车的手感', 40); await s.key('3'); await asyncio.sleep(.4); await s.key('Escape'); await s.see('测试结束', 20)
        t = await s.p.inner_text('#body'); assert '有异常' in t and '超时还没停稳' in t and '没有刹车记录：电机 3' in t, t
async def brakespace(b):                                     # 空格 = 紧急上锁；别的键无效；随后还能重做
    async with BK(b) as s:
        await begin(s); await s.key('Space'); await s.see('紧急上锁'); await s.key('Enter'); await s.see('轮：切到增稳', 20); s.fc.o['armed'] = True; await s.see('推油门到绿色'); await s.key('Escape'); await s.key('Enter'); await asyncio.sleep(.3); assert s.fc.o['armed']
        t = time.time(); await s.key('Space'); await asyncio.sleep(.1); assert not s.fc.o['armed']; await s.see('紧急上锁'); assert '飞控已上锁' in await s.p.inner_text('#body'); await s.key('Enter'); await s.see('轮：切到增稳', 20)
async def brakeauto(b):                                      # 不推油门，10 秒自动上锁：自己重来，不把这次的记录算进下一轮
    async with BK(b) as s: await begin(s); s.fc.o['armed'] = True; await s.see('自动上锁', 20); await s.see('第 1 轮：切到增稳', 20); s.fc.o['brake'] = (300, 9, 'stopped'); await fly(s); await s.see('第 1 轮完成', 20); t = await s.p.inner_text('#body'); assert t.count('0.32 秒') == 4, t      # 显示最近一条
async def brakeusb(b):                                       # 解锁时 USB 断开：明确告诉你电机不会自己停
    async with BK(b) as s:
        await begin(s); s.fc.o['armed'] = True; await s.see('推油门到绿色'); await s.p.evaluate('__gone()'); await s.see('电机不会自己停'); await s.p.screenshot(path='/tmp/shot_usb.png'); assert s.fc.o['armed'] and '马上用遥控器' in await s.p.inner_text('#body'); s.fc.o['armed'] = False; await s.key('Enter'); await s.see('轮：切到增稳', 30)
async def brakestuck(b):
    async with BK(b, stuck=[2]) as s: await begin(s); s.fc.o['armed'] = True; await s.see('有电机没转', 15); assert '电机 2' in await s.p.inner_text('#body'); s.fc.o['armed'] = False; await s.see('解锁后没有转起来'); await s.key('Escape'); await s.see('测试结束')
async def brakestall(b):                                     # 推油门时一个电机真停了：要报出来，别的不能误报
    async with BK(b) as s:
        await begin(s); o = s.fc.o; o['armed'] = True; await s.see('推油门到绿色区域'); o['stuck'] = [2]; await asyncio.sleep(2.5); o['thr'] = 33.; await s.see('油门收到底'); c = await s.p.evaluate("[1,2,3,4].map(m=>document.getElementById('m'+m).className.includes('bad')+document.getElementById('st'+m).textContent)"); assert c == ['false', 'true没有转', 'false', 'false'], c; await s.p.screenshot(path='/tmp/shot_stall.png', full_page=True); o['thr'] = 0.; await s.see('上锁，看电机怎么停'); o['armed'] = False
        await s.see('第 1 轮完成', 20); t = await s.p.inner_text('#body'); assert '解锁后停转：电机 2\n' in t, t
async def brakepre(b):                                       # 条件不满足就不让开始
    async with BK(b, pubarm=0, rc=False) as s: await s.key('Enter'); await s.see('没有收到遥控器'); s.fc.o['rc'] = True; await asyncio.sleep(.5); await s.key('Enter'); await s.see('飞控参数不对'); assert not s.fc.cmdlog
    async with BK(b, mode=3, shell=False) as s: await s.key('Enter'); await s.see('最后确认', 30); await s.key('Enter'); await s.see('控制台没有正常回答', 20); await s.key('Enter'); await s.see('测试结束')
    async with BK(b, mode=3) as s: await begin(s); s.fc.o['armed'] = True; await s.see('模式不对'); s.fc.o['armed'] = False; await s.see('不是增稳模式')
async def gps(b):                                            # 室内解不了锁：临时关 GPS，全断电，重连后立刻自动改回
    async with BK(b, badgps=True) as s:
        await s.key('Enter'); await s.see('不让解锁', 30); await s.key('Enter'); await s.see('现在全断电', 20); assert s.fc.writes == [0]; await s.key('Enter'); await s.see('没有全断电'); await s.key('Enter'); await s.see('现在全断电')
        await s.p.evaluate('__gone()'); s.fc.o['gps'] = False; await asyncio.sleep(.4); await s.key('Enter'); await s.see('最后确认', 40); assert s.fc.writes == [0, 201] and s.fc.gpscfg == 201
    async with BK(b, badgps=True) as s:                      # 中途不做了：改回来
        await s.key('Enter'); await s.see('不让解锁', 30); await s.key('Enter'); await s.see('现在全断电', 20); await s.key('Escape'); await s.see('测试结束', 20); assert s.fc.writes == [0, 201]
# ---- 桨检测、带桨运转 ----
async def propstop(b):                                       # 不装桨的测试里，有一个电机像是装了桨：自己停；确认没有桨后可以关掉检测
    async with S(b, props=[1], ec=(1, 8191), esc=(700, 7500)) as s:
        await s.go(['1']); await s.key('Enter'); await s.see('正在转'); t = time.time(); await s.see('像是装了桨：电机 1', 6); d = time.time() - t; assert not s.fc.val; await s.p.screenshot(path='/tmp/shot_prop.png', full_page=True)
        await s.key('n'); await s.see('看，是顺时针', 20); await s.key('Enter'); await s.see('测试结束'); return '%.1f 秒停' % d
async def propidle(b):                                       # 解锁测试：怠速时发现桨，紧急上锁
    async with BK(b, props=[3]) as s: await begin(s); s.fc.o['armed'] = True; await s.see('像是装了桨', 10); assert not s.fc.o['armed'] and '像是装了桨：电机 3' in await s.p.evaluate("document.getElementById('log').textContent"); assert s.fc.cmds[-1][1] == 400; await s.key('Escape'); await s.see('测试结束')
async def proplock(b):                                       # 带桨运转锁着；去掉锁以后，单独确认、默认 1000、最高 1500、不做无桨检测
    async with S(b) as s:
        G = "()=>[1,2].map(m=>document.getElementById('bug'+m).getAttribute('transform')+document.getElementById('nd'+m).getAttribute('transform'))"
        for v in ('1000', '1500', '2000'): await s.p.check('#opt input[value="%s"]' % v); assert await s.p.evaluate(G) == ['rotate(45 100 100)rotate(0.00 100 100)', 'rotate(-45 100 100)rotate(0.00 100 100)'], await s.p.evaluate(G)      # 目标固定在 45°，0 转竖直
        await s.key('Escape'); await s.see('选一个测试'); await s.key('4'); await s.see('现在不能用'); await s.key('Enter'); await s.see('选一个测试'); assert not s.fc.cmds
    t = open(ROOT + '/index.html', encoding='utf-8').read(); i = t.index("const PROP_LOCK='"); j = t.index("';", i); d = tempfile.mkdtemp(); open(d + '/index.html', 'w').write(t[:i] + "const PROP_LOCK='" + t[j:])
    async with S(b, test='4', url='file://' + d + '/index.html', props=[1, 2, 3, 4], ec=(1, 8191), esc=(700, 7500)) as s:
        assert await s.p.eval_on_selector_all('input[name=lv]', 'a=>a.map(x=>x.value+x.checked)') == ['1000true', '1500false']; await s.p.check('input[name=lv][value="1500"]'); await s.p.screenshot(path='/tmp/shot_prop3.png', full_page=True)
        for v in ('2', '3', '4', 'all'): await s.p.uncheck('#opt input[value="%s"]' % v)
        await s.key('Enter'); await s.see('再确认一次：带桨运转，1500'); await s.key('Enter'); await asyncio.sleep(.6); assert not s.fc.cmds; await s.key('p'); await s.see('看，是顺时针', 20); await s.key('Enter'); await s.see('测试结束')
        async with s.p.expect_download() as d: await s.key('s')
        assert (await d.value).suggested_filename.startswith('web_prop_20')
# ---- USB 插拔 ----
async def pull(s, n, early=False):                           # 第 n 轮：按提示拔、插
    await s.see('第 %d/8 轮：请' % n, 40); await asyncio.sleep(3.3 if n == 2 else .3); s.fc.unplug(); await s.p.evaluate('window.__out=1;__gone()'); await s.see('先不要插')
    if early: await s.p.evaluate('window.__out=0'); return
    await s.see('请插回 USB', 30); await asyncio.sleep(.5); await s.p.evaluate('window.__out=0')
FAST = None
def fast():                                                  # 等待时间缩短到 3 秒，其余不变
    global FAST
    if not FAST:
        d = tempfile.mkdtemp(); t = open(ROOT + '/index.html', encoding='utf-8').read(); assert 'SLEEP_S=40,LEFT_MIN=6,WAIT_PLUS=5,WAIT_MAV=8' in t
        open(d + '/index.html', 'w').write(t.replace('SLEEP_S=40,LEFT_MIN=6,WAIT_PLUS=5,WAIT_MAV=8', 'SLEEP_S=3,LEFT_MIN=.3,WAIT_PLUS=1,WAIT_MAV=2')); FAST = 'file://' + d + '/index.html'
    return FAST
async def usb(b):
    async with S(b, test='3', url=fast(), ver='511344ea') as s:
        await s.key('Enter')
        for n in range(1, 9): await pull(s, n, n == 4)
        await s.see('测试结束', 40); await s.p.screenshot(path='/tmp/shot_usb2.png', full_page=True); q = await s.p.inner_text('#body'); assert '8 轮都没有崩溃，正常' in q and '起作用：6 次，最长等了 38 秒' in q and '57 → 57' in q, q
        assert s.fc.heldpull == 6 and s.fc.holdn > 6 and not s.fc.cmds and not s.fc.writes, (s.fc.heldpull, s.fc.holdn)
        async with s.p.expect_download() as d: await s.key('s')
        x = await d.value; t = open(await x.path(), encoding='utf-8').read(); assert x.suggested_filename.startswith('web_usb_20') and '飞控固件 511344ea' in t and t.count('still open:') == 2 and s.fc.cmdlog.count('cat /proc/uptime') == 9, s.fc.cmdlog
async def usbguard(b):                                       # 诊断版报保护一次都没起作用：不能算正常；普通固件不发诊断命令
    async with S(b, test='3', url=fast(), ver='511344ea', guard=False) as s:
        await s.key('Enter')
        for n in range(1, 9): await pull(s, n)
        await s.see('测试结束', 40); q = await s.p.inner_text('#body'); assert '但保护只起作用 0 次，应该有 6 次' in q and '正常' not in q, q
async def usbcrash(b):                                       # 第 2 次拔线后崩溃：读出记录，停下；下次打开不再当成新的
    async with S(b, test='3', url=fast(), crash=2) as s:
        await s.key('Enter'); await pull(s, 1); await pull(s, 2); await s.see('测试结束', 40); q = await s.p.inner_text('#body'); assert '飞控崩溃过：fault_2027' in q and '动力电先不要断' in q, q
        assert any(c.startswith('cat /fs/microsd/fault_2027') for c in s.fc.cmdlog); await s.key('Delete'); await s.see('没有上传'); assert '拔下 5 秒再插回' in await s.p.inner_text('#body'); s.fc.unplug(); await s.key('Enter'); await s.menu('3'); await s.key('Enter'); await s.see('第 1/8 轮：请', 40)
        s.fc.files.append('fault_2027_01_02_17_00_00.log'); await s.key('Escape'); await s.see('测试结束'); await s.key('Delete'); await s.see('没有上传'); await s.key('Enter'); await s.menu('3'); await s.key('Enter'); await s.see('测试结束', 40); assert '崩溃过：fault_2027_01_02_17' in await s.p.inner_text('#body')
async def usbreboot(b):                                      # 重启了但没有记录；没有动力电；解锁
    async with S(b, test='3', url=fast(), reboot=3, armed=True) as s:
        await s.key('Enter'); await s.see('飞控是解锁状态'); s.fc.o['armed'] = False; s.fc.o['volt'] = 0.; await asyncio.sleep(1.2); await s.key('Enter'); await s.see('没有看到动力电', 20); s.fc.o['volt'] = 24.; await asyncio.sleep(.5); await s.key('Enter')
        for n in range(1, 4): await pull(s, n)
        await s.see('测试结束', 40); assert '飞控重启过' in await s.p.inner_text('#body')
async def smooth(b):                                        # 起转时页面不抖，指针不先摆一下再归零；右摆为正，左摆为负
    async with S(b, ec=(1, 8191), esc=(700, 7500)) as s:
        y = await s.p.evaluate("[...document.querySelectorAll('#opt input')].map(x=>[x.value,x.getBoundingClientRect().top])"); y = dict(y); assert y['1'] == y['all'] < y['1000'] == y['1500'] == y['2000'], y
        await s.p.screenshot(path='/tmp/shot_opt.png')
        await s.go(['1', '2', '3', '4', 'all']); await s.p.evaluate("()=>{window.__f=[];const g=()=>{const t=document.getElementById('title').textContent,q=m=>+document.getElementById('nd'+m).getAttribute('transform').match(/-?[\\d.]+/)[0];__f.push([t,document.getElementById('air').getBoundingClientRect().top,q(1),q(2),document.getElementById('ac1').textContent,document.getElementById('ac2').textContent]);requestAnimationFrame(g)};g()}")
        await s.key('Enter')
        for i in range(4): await s.see(('顺', '逆')[i % 2] + '时针吗', 40); await s.key('Enter')
        await s.see('四个电机一起转正在转', 20); await asyncio.sleep(2); await s.p.screenshot(path='/tmp/shot_fan.png', full_page=True); f = await s.p.evaluate('__f')
        for name, c in (('电机 1（右前）', 2), ('电机 2（右后）', 3)):
            w = [x for x in f if x[0].startswith(name) and ('秒后开始' in x[0] or '正在转' in x[0])]; assert len({x[1] for x in w}) == 1, {x[1] for x in w}
            a = [abs(x[c]) for x in w]; assert max(a) > 43 and all(q >= p - .6 for p, q in zip(a, a[1:])), '指针往回摆'; assert (w[-1][c] > 0) == (c == 2)
        assert f[-1][4] == f[-1][5] == '1499', f[-1]                # 都不带负号
        q = await s.p.evaluate("[1,2,3,4].map(m=>{const c=document.getElementById('m'+m);return [c.className,c.querySelector('svg').getBoundingClientRect().left>c.querySelector('b').getBoundingClientRect().left]})"); assert q == [['m R run', True], ['m R run', True], ['m run', False], ['m run', False]], q
        A = "()=>new Promise(r=>{const g=m=>+document.getElementById('gh'+m).getAttribute('transform').match(/-?[\\d.]+/)[0],a=[g(1),g(2)];setTimeout(()=>r([((g(1)-a[0])%360+360)%360,((g(2)-a[1])%360+360)%360]),150)})"
        d = await s.p.evaluate(A); assert 5 < d[0] < 180 < d[1] < 355, d     # 1 顺时针、2 逆时针
        await s.p.keyboard.press('Space'); await asyncio.sleep(2); assert await s.p.evaluate("document.querySelectorAll('.m.run').length") == 0
async def armed0(b):
    async with S(b, armed=True) as s: await asyncio.sleep(.4); await s.key('Enter'); await s.see('解锁状态'); assert not s.fc.cmds; s.fc.o['armed'] = False; await asyncio.sleep(1.2); await s.key('Enter'); await s.see('最后确认')
async def armed1(b):
    async with S(b) as s: await s.spin('1'); s.fc.o['armed'] = True; await s.see('已停止', 3); assert not s.fc.val; await s.key('Enter'); await s.see('解锁状态'); n = len(s.fc.cmds); await asyncio.sleep(1); assert n == len(s.fc.cmds)
async def nopower(b):
    async with S(b, online=0b1011) as s: await asyncio.sleep(.4); await s.key('Enter'); await s.see('电调没有全部在线'); assert '3 左后' in await s.p.inner_text('#body'); s.fc.o.update(online=15, volt=12.); await s.key('Enter'); await s.see('电压太低'); s.fc.o['volt'] = 24.; await asyncio.sleep(.3); await s.key('Enter'); await s.see('最后确认')
async def nostart(b):
    async with S(b, dead=[2]) as s: await s.go('2'); await s.key('Enter'); await s.see('4 秒后没有在转', 15); assert not s.fc.val; await s.key('Escape'); await s.see('测试结束')
async def wrong(b):
    async with S(b, cross={3: 1}) as s: await s.go('1'); await s.key('Enter'); await s.see('看，是顺时针', 20); assert '不该转的电机也转了：3' in await s.p.inner_text('#body'); await s.key('Escape'); await s.see('哪里不正常'); await s.key('4'); await s.see('已记下'); await s.key('Enter'); await s.see('测试结束')
async def deny(b):
    async with S(b, deny=True) as s: await s.go('1'); await s.key('Enter'); await s.see('飞控拒绝了电机测试', 10)
async def mute(b):                                            # 飞控不再发数据
    async with S(b) as s: await s.spin('1'); t = time.time(); s.fc.o['mute'] = True; r = await s.stopped(t, 1.6); return r
async def cancel(b):
    async with S(b) as s: await s.go('1'); await s.key('Enter'); await s.see('秒后开始'); await s.key('Space'); await s.see('已取消'); await asyncio.sleep(1); assert not s.fc.cmds; await s.key('Enter'); await s.see('看，是顺时针', 20)
async def hold(b):                                            # 一直按住回车，不能一路确认下去
    async with S(b) as s:
        await asyncio.sleep(.4)
        for _ in range(60): await s.p.keyboard.down('Enter'); await asyncio.sleep(.05)
        assert '最后确认' in await s.p.inner_text('#title') and not s.fc.cmds
async def noport(b):
    async with S(b) as s: await s.p.evaluate('window.__nopick=1'); await asyncio.sleep(.4); await s.key('Enter'); await s.see('没有连上'); await s.p.evaluate('window.__nopick=0;window.__busy=1'); await s.key('Enter'); await asyncio.sleep(.5); assert '占用' in await s.p.inner_text('#body'); await s.p.evaluate('window.__busy=0'); await s.key('Enter'); await s.see('最后确认')
async def upload(b):
    async with S(b) as s:
        got = []; mode = [201]
        async def h(r):
            if r.request.method == 'OPTIONS': return await r.fulfill(status=204, headers={'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*'})
            got.append(r.request)
            await (r.abort() if mode[0] == 0 else r.fulfill(status=mode[0], headers={'access-control-allow-origin': '*'}, body='{}'))
        await s.cx.route('https://api.github.com/**', h); E = "document.activeElement.blur()"
        await s.go('1'); await s.key('Escape'); await s.see('测试结束'); await s.key('Enter'); await s.see('还没有设置令牌')           # 没设置：当场设置，日志不丢
        await s.p.fill('#repo', 'a/logs'); q = await s.p.get_attribute('#mk', 'href'); assert 'contents=write' in q and 'target_name=a' in q
        await s.p.screenshot(path='/tmp/shot_cfg.png', full_page=True)
        await s.p.fill('#tok', 'SECRET'); mode[0] = 404; await s.p.click('#savecfg'); ok = lambda t: s.p.wait_for_function("t=>document.getElementById('cfgmsg').textContent.includes(t)", arg=t, timeout=9000)
        await ok('没有这个仓库的写权限'); mode[0] = 201; await s.p.click('#savecfg'); await ok('试传成功'); await s.p.evaluate(E); n = len(got)
        for m, want in ((401, '令牌无效'), (0, '网络不通')): mode[0] = m; await s.key('Enter'); await s.see(want)
        k = len(got); mode[0] = 0; await s.key('Enter'); await s.see('正在上传'); await asyncio.sleep(.3); mode[0] = 422; await s.see('已上传'); assert len(got) == k + 2     # 第一次断线但其实传到了
        import json; x = got[-1]; assert '/repos/a/logs/contents/logs/20' in x.url and x.headers['authorization'] == 'Bearer SECRET' and '/logs/try/' in got[0].url
        t = base64.b64decode(json.loads(x.post_data)['content']).decode(); assert '台架网页' in t and 'SECRET' not in t; s.errs = [e for e in s.errs if 'Failed to load' not in e]
async def update(b):                                          # 网址方式：断网能开；有新版自动换；下载坏了不换
    d = tempfile.mkdtemp(); shutil.copytree(ROOT, d, dirs_exist_ok=True)
    H = type('H', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None, '__init__': lambda z, *a: http.server.SimpleHTTPRequestHandler.__init__(z, *a, directory=d)})
    sv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=sv.serve_forever, daemon=True).start(); u = 'http://127.0.0.1:%d/' % sv.server_port; cx = await b.new_context(); p = await cx.new_page()
    w = lambda t: p.wait_for_function("t=>document.getElementById('ver').textContent.includes(t)", arg=t, timeout=15000)
    cur = open(d + '/index.html').read(); V = cur.split("const VER='")[1].split("'")[0]
    try:
        await p.goto(u); await w(V + '（最新'); await cx.set_offline(True); await p.reload(); await w('没有网络'); await cx.set_offline(False)
        open(d + '/version.json', 'w').write('{"version":"9.9.9"}'); await p.reload(); await w('下载失败')        # 网页还是旧的：版本对不上，不换
        open(d + '/index.html', 'w').write(cur.replace("VER='" + V, "VER='9.9.9")); await p.reload(); await w('v9.9.9（最新'); await cx.set_offline(True); await p.reload(); await w('9.9.9（没有网络')
    finally: sv.shutdown(); await cx.close()
ALL = [full, space, button, hidden, blur, crash, frozen, unplug, rpm, rpmbad, brake, brakebad, brakespace, brakeauto, brakeusb, brakestuck, brakestall, brakepre, gps, smooth, propstop, propidle, proplock, usb, usbguard, usbcrash, usbreboot, armed0, armed1, nopower, nostart, wrong, deny, mute, cancel, hold, noport, upload, update]
async def main():
    bad = 0; sem = asyncio.Semaphore(8); pick = [f for f in ALL if len(sys.argv) < 2 or f.__name__ in sys.argv[1:]]
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--autoplay-policy=no-user-gesture-required'])
        async def one(f):
            nonlocal bad
            async with sem:
                try: r = await f(b); print('✅', f.__name__, r or '', flush=True)
                except Exception as e: bad += 1; print('❌', f.__name__, str(e)[:400] or traceback.format_exc(), flush=True)
        await asyncio.gather(*map(one, pick)); await b.close()
    print('通过 %d / %d' % (len(pick) - bad, len(pick))); sys.exit(bool(bad))
asyncio.run(main())
