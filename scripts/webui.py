#!/usr/bin/env python3
"""本地 WebUI：看刷课进度、点按钮跑各种任务。

零依赖（只用标准库 + 已有的 playwright），默认 http://127.0.0.1:8788

接口：
  GET  /               页面
  GET  /api/status     课程进度 + 各类任务点明细 + 当前任务 + 日志尾巴
  GET  /api/log?name=  某个日志文件的内容
  POST /api/run        {"action": "video|article|discuss|homework|all|exam", "workers": 3, "submit": false}
  POST /api/stop       停掉当前任务

读进度需要 Chrome 开着（CDP 9223）；它自己开一个临时标签页读，读完就关，
不会打扰正在刷课的那个标签页。
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'scripts')
PY = sys.executable

sys.path.insert(0, SCRIPTS)
import config  # noqa: E402
import accounts  # noqa: E402

CFG = config.load()
PORT = CFG['webui_port']
CDP = CFG['cdp_port']
COURSE_URL = CFG['course_url']
LOG_DIR = os.path.join(ROOT, '.tmp')

CACHE = {'ts': 0.0, 'data': None}
STATE = {'proc': None, 'action': None, 'started': 0.0, 'log': None}
LOCK = threading.Lock()


# ---------------------------------------------------------------- Chrome / 进度

def cdp_alive():
    try:
        urllib.request.urlopen(f'http://127.0.0.1:{CDP}/json/version', timeout=2)
        return True
    except Exception:
        return False


def read_course(force=False):
    """返回课程进度结构；5 秒内复用缓存。"""
    if not force and CACHE['data'] and time.time() - CACHE['ts'] < 5:
        return CACHE['data']
    if not cdp_alive():
        return {'chrome': False, 'error': 'Chrome 没开（先在菜单里选 1 启动）'}

    sys.path.insert(0, SCRIPTS)
    from hw_backend import ensure_temp_dir
    from extract_course import extract_course_info
    ensure_temp_dir()
    from playwright.sync_api import sync_playwright

    data = {'chrome': True, 'ok': False}
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{CDP}')
        ctx = browser.contexts[0]
        page = ctx.new_page()
        try:
            page.goto(COURSE_URL, wait_until='domcontentloaded', timeout=60000)
            page.wait_for_timeout(4500)
            info = extract_course_info(page)
            sched = info.get('schedules') or {}
            kinds = {}
            for key, label in (('videos', '视频'), ('articles', '图文'), ('discussions', '讨论')):
                items = info.get(key) or []
                done = 0
                rows = []
                for it in items:
                    try:
                        p = float(sched.get(str(it['id']), 0) or 0)
                    except (TypeError, ValueError):
                        p = 0.0
                    if p >= 0.999:
                        done += 1
                    rows.append({'id': it['id'], 'name': it.get('name', ''), 'p': round(p * 100, 1)})
                kinds[key] = {'label': label, 'done': done, 'total': len(items), 'rows': rows}
            exam_tab = any('examination.xuetangx.com' in (p.url or '') for p in ctx.pages)
            data.update({
                'ok': True,
                'exam_tab': exam_tab,
                'total': info.get('total_schedule'),
                'kinds': kinds,
                'course': {'id': info.get('course_id'), 'classroom': info.get('classroomid'),
                           'sign': info.get('sign')},
            })
        except Exception as exc:
            data['error'] = f'{type(exc).__name__}: {exc}'
        finally:
            try:
                page.close()
            except Exception:
                pass
            browser.close()

    CACHE.update({'ts': time.time(), 'data': data})
    return data


# ---------------------------------------------------------------- 任务控制

ACTIONS = {
    'video': (['brush_parallel.py'], '视频（并发）'),
    'article': (['brush_all.py', '--skip-videos', '--skip-discussions', '--skip-homework'], '图文'),
    'discuss': (['brush_all.py', '--skip-videos', '--skip-articles', '--skip-homework'], '讨论'),
    'homework': (['batch_exercises.py', '--answers', '.tmp/ex_answers.json',
                  '--stem-map', '.tmp/exercises.json'], '作业'),
    'all': (['brush_all.py'], '全部'),
    'exam': (['exam.py', '--answers', '.tmp/exam_answers.json'], '期末考试'),
}


def tail(path, n=40):
    if not os.path.exists(path):
        return ''
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        lines = fh.readlines()
    return ''.join(lines[-n:])


def current_proc_state():
    p = STATE['proc']
    if p is None:
        return {'running': False}
    code = p.poll()
    if code is None:
        return {'running': True, 'action': STATE['action'], 'pid': p.pid,
                'elapsed': int(time.time() - STATE['started']), 'log': STATE['log']}
    STATE['proc'] = None
    STATE['action'] = None
    return {'running': False, 'last_exit': code, 'log': STATE['log']}


def start_action(action, params):
    with LOCK:
        st = current_proc_state()
        if st.get('running'):
            return {'ok': False, 'error': f"已经在跑 {st.get('action')}，先停掉"}
        if action not in ACTIONS:
            return {'ok': False, 'error': '未知动作'}
        script, _label = ACTIONS[action]
        args = [PY, '-u', os.path.join(SCRIPTS, script[0]), *script[1:]]
        if action == 'video':
            workers = int(params.get('workers') or 3)
            args += ['--workers', str(max(1, min(workers, 6)))]
        if action == 'exam' and params.get('submit'):
            args.append('--submit')

        log_path = os.path.join(LOG_DIR, f'webui_{action}.log')
        os.makedirs(LOG_DIR, exist_ok=True)
        fh = open(log_path, 'w', encoding='utf-8')
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        proc = subprocess.Popen(args, cwd=ROOT, env=env, stdout=fh, stderr=subprocess.STDOUT)
        STATE.update({'proc': proc, 'action': action, 'started': time.time(), 'log': log_path})
        return {'ok': True, 'pid': proc.pid, 'action': action, 'log': log_path}


def stop_action():
    with LOCK:
        p = STATE['proc']
        if not p or p.poll() is not None:
            return {'ok': False, 'error': '没有在跑的任务'}
        p.terminate()
        try:
            p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill()
        STATE['proc'] = None
        return {'ok': True}


# ---------------------------------------------------------------- 页面

PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>刷课控制台 · 体育与社会</title>
<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin:0; font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
       background:#0f1115; color:#e6e8ee; }
header { padding:16px 22px; border-bottom:1px solid #222733; display:flex;
         align-items:center; gap:18px; flex-wrap:wrap; }
h1 { font-size:16px; margin:0; font-weight:600; }
.badge { font-size:12px; padding:2px 8px; border-radius:999px; background:#1d2432; color:#8fa3c8; }
main { padding:18px 22px 40px; max-width:1280px; }
.big { display:flex; align-items:baseline; gap:12px; margin-bottom:6px; }
.big .num { font-size:34px; font-weight:700; letter-spacing:-1px; }
.bar { height:8px; background:#1a1f2b; border-radius:99px; overflow:hidden; margin:8px 0 18px; }
.bar > i { display:block; height:100%; background:linear-gradient(90deg,#3b82f6,#22d3ee); }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); gap:14px; }
.card { background:#141922; border:1px solid #202634; border-radius:12px; padding:14px 16px; }
.card h2 { font-size:13px; margin:0 0 8px; color:#9fb0cc; font-weight:600; letter-spacing:.3px; }
.card .n { font-size:22px; font-weight:700; }
.card .sub { font-size:12px; color:#7c8aa5; }
.card .bar { height:6px; margin:10px 0 0; }
.controls { display:flex; gap:8px; flex-wrap:wrap; margin:22px 0 10px; align-items:center; }
button { background:#1f2937; color:#dbe4f5; border:1px solid #2c3a4f; border-radius:8px;
         padding:8px 14px; font-size:13px; cursor:pointer; }
button:hover { background:#26344a; }
button.primary { background:#2563eb; border-color:#2563eb; color:#fff; }
button.danger { background:#7f1d1d; border-color:#991b1b; color:#fee; }
input[type=number] { width:64px; background:#111722; color:#dbe4f5; border:1px solid #2c3a4f;
                     border-radius:8px; padding:7px 8px; }
.status { font-size:12px; color:#8fa3c8; margin-left:6px; }
table { width:100%; border-collapse:collapse; font-size:12.5px; margin-top:6px; }
th,td { text-align:left; padding:5px 6px; border-bottom:1px solid #1b2130; }
th { color:#7c8aa5; font-weight:600; }
td.p { width:64px; color:#9fb0cc; }
tr.done td { color:#4ade80; }
pre#log { background:#0b0e14; border:1px solid #202634; border-radius:10px; padding:12px;
          height:300px; overflow:auto; font-size:12px; line-height:1.45; color:#a8b6cf; }
section { margin-top:26px; }
h3 { font-size:13px; color:#9fb0cc; margin:0 0 8px; font-weight:600; }
.tabs { display:flex; gap:6px; margin-bottom:8px; }
.tabs button { padding:5px 10px; font-size:12px; }
.tabs button.on { background:#2563eb; border-color:#2563eb; color:#fff; }
</style></head>
<body>
<header>
  <h1>体育与社会 · 刷课控制台</h1>
  <span class="badge" id="chrome">检测 Chrome…</span>
  <span class="badge" id="task">空闲</span>
  <span style="flex:1"></span>
  <span class="badge" id="acct">账号 --</span>
  <select id="acctSel" style="background:#111722;color:#dbe4f5;border:1px solid #2c3a4f;border-radius:8px;padding:6px 8px"></select>
  <button onclick="switchAccount()" style="padding:6px 10px">切换账号</button>
  <button onclick="startChrome()" style="padding:6px 10px">启动 Chrome</button>
</header>
<main>
  <div class="big"><span class="num" id="total">--</span><span class="sub" style="color:#7c8aa5">课程总进度</span></div>
  <div class="bar"><i id="totalbar" style="width:0%"></i></div>

  <div class="cards" id="cards"></div>

  <div class="controls">
    <button class="primary" onclick="run('video')">刷视频</button>
    <input type="number" id="workers" value="3" min="1" max="6" title="并发标签页">
    <button onclick="run('article')">刷图文</button>
    <button onclick="run('discuss')">刷讨论</button>
    <button onclick="run('homework')">做作业</button>
    <button onclick="run('exam')">考试作答</button>
    <button class="danger" onclick="stopTask()">停止当前任务</button>
    <span class="status" id="msg"></span>
  </div>

  <section>
    <div class="tabs" id="tabs"></div>
    <table id="rows"><thead><tr><th style="width:64px">进度</th><th>任务点</th></tr></thead><tbody></tbody></table>
  </section>

  <section>
    <h3>任务日志</h3>
    <pre id="log">（还没有日志）</pre>
  </section>
</main>
<script>
let curTab = 'videos';
async function api(path, opts) {
  const r = await fetch(path, opts);
  return r.json();
}
function pct(n){ return (n==null? '--' : n + '%'); }

async function refresh() {
  const st = await api('/api/status');
  document.getElementById('chrome').textContent = st.course?.chrome ? 'Chrome 已连接' : (st.course?.error || 'Chrome 未连接');
  const total = st.course?.ok ? st.course.total : null;
  document.getElementById('total').textContent = pct(total);
  document.getElementById('totalbar').style.width = (total || 0) + '%';

  const kinds = st.course?.kinds || {};
  const cards = document.getElementById('cards');
  cards.innerHTML = '';
  for (const k of ['videos','articles','discussions']) {
    const d = kinds[k]; if (!d) continue;
    const pc = d.total ? Math.round(d.done / d.total * 100) : 0;
    cards.insertAdjacentHTML('beforeend', `
      <div class="card" onclick="curTab='${k}';renderRows()">
        <h2>${d.label}</h2>
        <div><span class="n">${d.done}</span><span class="sub"> / ${d.total} 完成</span></div>
        <div class="bar"><i style="width:${pc}%"></i></div>
      </div>`);
  }
  const jobs = st.jobs || {};
  cards.insertAdjacentHTML('beforeend', `
    <div class="card"><h2>作业 / 考试</h2>
      <div><span class="n">${st.homework_done ?? '--'}</span><span class="sub"> / ${st.homework_total ?? '--'} 作业提交</span></div>
      <div class="sub" style="margin-top:6px">考试：${st.exam || '未开始'}</div>
    </div>`);

  const task = st.task || {};
  document.getElementById('task').textContent = task.running
      ? `运行中：${task.action}（${task.elapsed}s）`
      : (task.last_exit !== undefined ? `空闲（上次退出码 ${task.last_exit}）` : '空闲');

  if (!document.getElementById('tabs').children.length) {
    for (const [k,label] of [['videos','视频'],['articles','图文'],['discussions','讨论']]) {
      const b = document.createElement('button');
      b.textContent = label; b.dataset.k = k;
      b.onclick = () => { curTab = k; renderRows(); };
      document.getElementById('tabs').appendChild(b);
    }
  }
  renderRows(st);
  const logBox = document.getElementById('log');
  if (st.log_tail) {
    const stick = logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 30;
    logBox.textContent = st.log_tail;
    if (stick) logBox.scrollTop = logBox.scrollHeight;
  }
}

function renderRows(st) {
  st = st || window.__last || {};
  window.__last = st;
  for (const b of document.getElementById('tabs').children) b.classList.toggle('on', b.dataset.k === curTab);
  const d = (st.course?.kinds || {})[curTab]; if (!d) return;
  const tb = document.querySelector('#rows tbody');
  tb.innerHTML = d.rows.map(r => `
    <tr class="${r.p >= 99.9 ? 'done' : ''}">
      <td class="p">${r.p.toFixed(1)}%</td>
      <td>${r.name || r.id}</td>
    </tr>`).join('');
}

async function loadAccounts() {
  const d = await api('/api/accounts');
  document.getElementById('acct').textContent = '账号 ' + d.current;
  const sel = document.getElementById('acctSel');
  sel.innerHTML = (d.accounts || []).map(n =>
    `<option value="${n}" ${n === d.current ? 'selected' : ''}>${n}</option>`).join('');
}
async function switchAccount() {
  const name = document.getElementById('acctSel').value;
  const r = await api('/api/account', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({name})});
  document.getElementById('msg').textContent = r.ok ? (r.hint || '已切换') : (r.error || '切换失败');
  await loadAccounts(); refresh();
}
async function startChrome() {
  document.getElementById('msg').textContent = '正在启动 Chrome…';
  const r = await api('/api/chrome', {method:'POST'});
  document.getElementById('msg').textContent = (r.ok ? '✓ ' : '✗ ') + (r.msg || '');
  refresh();
}
async function run(action) {
  const workers = document.getElementById('workers').value || 3;
  const r = await api('/api/run', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({action, workers: Number(workers)})});
  document.getElementById('msg').textContent = r.ok ? `已启动 ${action}（pid ${r.pid}）` : (r.error || '启动失败');
  refresh();
}
async function stopTask() {
  const r = await api('/api/stop', {method:'POST'});
  document.getElementById('msg').textContent = r.ok ? '已停止' : (r.error || '没在跑');
  refresh();
}
loadAccounts();
refresh();
setInterval(refresh, 4000);
</script>
</body></html>'''


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = 'xuetangx-webui/1.0'

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        raw = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ('/', '/index.html'):
            return self._send(200, PAGE, 'text/html; charset=utf-8')
        if parsed.path == '/api/status':
            course = read_course()
            st = current_proc_state()
            log_path = st.get('log')
            payload = {
                'course': course,
                'account': config.load().get('account', 'default'),
                'task': st,
                'log_tail': tail(log_path) if log_path else '',
                'homework_total': 36,
                'homework_done': _homework_done(),
                'exam': ('已交卷（结果页开着）' if course.get('exam_tab') else _exam_state()),
            }
            return self._send(200, json.dumps(payload, ensure_ascii=False))
        if parsed.path == '/api/accounts':
            cfg = config.load()
            return self._send(200, json.dumps({
                'ok': True,
                'current': cfg.get('account', 'default'),
                'accounts': accounts.list_accounts(),
                'profile': accounts.ensure_profile(),
            }, ensure_ascii=False))
        if parsed.path == '/api/log':
            name = urllib.parse.parse_qs(parsed.query).get('name', [''])[0]
            path = os.path.join(LOG_DIR, name)
            if not os.path.abspath(path).startswith(os.path.abspath(LOG_DIR)):
                return self._send(400, json.dumps({'ok': False, 'error': 'bad path'}))
            return self._send(200, json.dumps({'ok': True, 'text': tail(path, 200)}, ensure_ascii=False))
        return self._send(404, json.dumps({'ok': False, 'error': 'not found'}))

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else b'{}'
        try:
            data = json.loads(body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            data = {}
        if self.path == '/api/run':
            CACHE.update({'ts': 0, 'data': None})
            return self._send(200, json.dumps(start_action(data.get('action'), data), ensure_ascii=False))
        if self.path == '/api/chrome':
            import boot
            ok, msg = boot.ensure_chrome()
            return self._send(200, json.dumps({'ok': ok, 'msg': msg}, ensure_ascii=False))
        if self.path == '/api/account':
            name = (data.get('name') or '').strip()
            if not name:
                return self._send(200, json.dumps({'ok': False, 'error': '缺少 name'}, ensure_ascii=False))
            cfg = config.load()
            old_name = cfg.get('account', 'default')
            killed = accounts.kill_chrome(accounts.ensure_profile(old_name))
            config.set_value('account', name)
            accounts.ensure_profile(name)
            CACHE.update({'ts': 0, 'data': None})
            return self._send(200, json.dumps({
                'ok': True, 'from': old_name, 'to': name, 'killed': killed,
                'hint': f'切到 {name}：点「启动 Chrome」用新 profile 打开，然后登录这个账号',
            }, ensure_ascii=False))
        if self.path == '/api/stop':
            return self._send(200, json.dumps(stop_action(), ensure_ascii=False))
        return self._send(404, json.dumps({'ok': False, 'error': 'not found'}))


def _homework_done():
    path = os.path.join(LOG_DIR, 'exercise_results.json')
    if not os.path.exists(path):
        return None
    try:
        rows = json.load(open(path, encoding='utf-8'))
        return sum(1 for r in rows if r.get('status') == 'submitted')
    except Exception:
        return None


def _exam_state():
    for name in os.listdir(LOG_DIR) if os.path.isdir(LOG_DIR) else []:
        if name.startswith('webui_exam'):
            text = tail(os.path.join(LOG_DIR, name), 200)
            if '完成' in text or '交卷' in text:
                return '已作答（日志见下）'
            return '进行中'
    return '未开始'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.makedirs(LOG_DIR, exist_ok=True)
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    print(f'WebUI: http://127.0.0.1:{PORT}')
    print('Ctrl+C 结束（不会停掉正在跑的刷课任务）')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n已退出')


if __name__ == '__main__':
    main()
