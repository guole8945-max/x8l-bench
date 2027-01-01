"""用法：python3 test/test_page.py [用例…]   需要 pip install playwright pymavlink 和 google-chrome"""
import asyncio, base64, http.server, os, shutil, sys, tempfile, threading, time, traceback
from playwright.async_api import async_playwright
from fakefc import FC
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs')
MOCK = """(()=>{let c=null,p,L={};const un=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0));
window.__rx=s=>{try{c&&c.enqueue(un(s))}catch{}};window.__gone=()=>{const x=c;c=null;window.__dead=1;L.disconnect&&L.disconnect({target:p});try{x&&x.error(new DOMException('lost','NetworkError'))}catch{}};
p={getInfo:()=>({usbVendorId:0x26ac,usbProductId:0x32}),async open(){if(window.__busy)throw new DOMException('busy','NetworkError');if(c)throw new DOMException('open','InvalidStateError');window.__dead=0;
p.readable=new ReadableStream({start(x){c=x},cancel(){c=null}});p.writable=new WritableStream({async write(b){if(window.__dead)throw new DOMException('lost','NetworkError');await window.__tx(btoa(String.fromCharCode(...b)))}})},async close(){c=null}};
Object.defineProperty(navigator,'serial',{value:{getPorts:async()=>window.__granted?[p]:[],requestPort:async()=>{if(window.__nopick)throw new DOMException('x','NotFoundError');window.__granted=1;return p},addEventListener:(k,f)=>{L[k]=f}}})})()"""
URL = 'file://' + os.path.realpath(ROOT) + '/index.html'

class S:                                                      # 一个用例：一个网页 + 一个模拟飞控
    def __init__(s, br, **o): s.br, s.fc, s.o = br, FC(**o), o
    async def __aenter__(s):
        s.cx = await s.br.new_context(accept_downloads=True); s.p = await s.cx.new_page(); s.errs = []
        s.p.on('pageerror', lambda e: s.errs.append(str(e))); s.p.on('console', lambda m: m.type == 'error' and s.errs.append(m.text))
        await s.p.expose_function('__tx', lambda b: s.fc.feed(base64.b64decode(b))); await s.p.add_init_script(MOCK); await s.p.goto(URL)
        s.q = []; s.task = [asyncio.create_task(x) for x in (s.clock(), s.pump())]; return s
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
            await s.p.check('#opt input[value="%d"]' % t); await s.spin('1'); await asyncio.sleep(.8); assert abs(s.fc.rpm[0] - t) < 8, (o, t, s.fc.rpm[0]); assert abs(int(await s.p.inner_text('#ac1')) - t) < 9 and await s.p.inner_text('#tg1') == str(t); out.append(round(s.fc.rpm[0]))
            if t == 2000: await s.p.screenshot(path='/tmp/shot_dial.png'); x = await s.p.inner_text('#el1'); assert '0.50 A' in x and '无数据' in x
    return out
async def rpmbad(b):                                         # 换算不了或超过油门上限：不转
    async with S(b, ec=(1, 8191)) as s: await asyncio.sleep(.4); await s.key('Enter'); await s.see('没有读到电调的转速范围', 30); assert not s.fc.cmds
    async with S(b, ec=(1, 8191), esc=(600, 7500)) as s: await s.p.check('#opt input[value="2000"]'); await asyncio.sleep(.4); await s.p.evaluate("document.activeElement.blur()"); await s.key('Enter'); await s.see('这个转速不能测'); assert not s.fc.cmds
    async with S(b, ec=(1000, 7500)) as s: await s.spin('1'); await s.see('看，是顺时针'); assert '超过 5%' not in await s.p.inner_text('#body')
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
ALL = [full, space, button, hidden, blur, crash, frozen, unplug, rpm, rpmbad, armed0, armed1, nopower, nostart, wrong, deny, mute, cancel, hold, noport, upload, update]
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
