#!/usr/bin/env python3
"""作业答题的浏览器后端抽象。

两条路：

1. ``PlaywrightBackend``（默认）
   直接用 playwright 通过 CDP 接管已经开了 ``--remote-debugging-port`` 的 Chrome。
   不依赖任何 Chrome 扩展，本项目里视频/图文/讨论也走同一条路。

2. ``OpenCliBackend``
   走 ``opencli``（npm: ``@jackwener/opencli``）的 ``browser`` 原语。需要在同一个
   Chrome 里装 Browser Bridge 扩展（chrome://extensions → 开发者模式 → 加载已解压）。

两者对外只暴露三件事：``eval_js`` / ``click`` / ``fill``，参数都是 CSS 选择器（+ 序号），
所以 homework.py 不必关心是哪条路。
"""
import json
import os
import shutil
import subprocess

# 派发完整鼠标事件序列：Vue 组件只认三连，单独 click() 常常没反应
CLICK_JS = r'''([sel, idx]) => {
    const els = [...document.querySelectorAll(sel)];
    const el = els[idx || 0];
    if (!el) return {ok: false, error: 'element not found: ' + sel + '[' + (idx || 0) + ']'};
    el.scrollIntoView({block: 'center'});
    el.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
    el.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
    el.dispatchEvent(new MouseEvent('click', {bubbles: true}));
    return {ok: true};
}'''

FILL_JS = r'''([sel, text]) => {
    const el = document.querySelector(sel);
    if (!el) return {ok: false, error: 'element not found: ' + sel};
    el.focus();
    el.value = text;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    return {ok: true, value: el.value};
}'''


class BackendError(RuntimeError):
    pass


def ensure_temp_dir():
    """把 TEMP/TMP/TMPDIR 指到项目内 .tmp/。

    这台机器上 playwright 在 %TEMP% 建 artifacts 目录会 EPERM（沙箱/权限限制），
    bat 里已经设了环境变量；直接跑 python 的人也帮一把。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tmp = os.path.join(root, '.tmp')
    try:
        os.makedirs(tmp, exist_ok=True)
    except OSError:
        return
    for key in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[key] = tmp


class PlaywrightBackend:
    """playwright + CDP，不需要浏览器扩展。"""

    name = 'playwright'

    def __init__(self, page, close=None):
        self.page = page
        self._close = close

    @classmethod
    def attach(cls, port, url_filter='xuetangx.com', new_tab=False):
        """new_tab=True 时另开一个标签页操作，不去碰正在刷视频的那个页面。"""
        from playwright.sync_api import sync_playwright

        ensure_temp_dir()
        pw = sync_playwright().start()
        browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{port}')
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        if new_tab:
            page = ctx.new_page()
        else:
            page = next((p for p in ctx.pages if url_filter and url_filter in (p.url or '')), None)
            if page is None:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def _close():
            try:
                browser.close()
            finally:
                pw.stop()

        return cls(page, close=_close)

    def close(self):
        if self._close:
            self._close()

    @property
    def url(self):
        return self.page.url

    def goto(self, url):
        self.page.goto(url, wait_until='domcontentloaded', timeout=60000)

    def eval_js(self, js, *args):
        # playwright 的 evaluate 只收一个参数，多参数要打包成列表
        return self.page.evaluate(js, list(args)) if args else self.page.evaluate(js)

    def click(self, selector, index=0):
        return self.eval_js(CLICK_JS, selector, index)

    def fill(self, selector, text):
        return self.eval_js(FILL_JS, selector, text)

    def wait(self, ms):
        self.page.wait_for_timeout(ms)


class OpenCliBackend:
    """opencli browser 原语（需要 Browser Bridge 扩展），命令形态与 v2 一致。

    命令形如：``opencli browser eval '<js>' --session hw``，输出是
    ``{"ok": true, "data": ...}`` 这种 JSON 信封。

    Windows 上没有 ``opencli.exe``，全局装的是 ``opencli.cmd``；直接
    ``subprocess.run(['opencli', ...])`` 会 FileNotFoundError，所以这里优先用
    ``node <npm>/node_modules/@jackwener/opencli/dist/src/main.js`` 跑。
    """

    name = 'opencli'

    def __init__(self, session='hw', opencli=None):
        self.session = session
        self.opencli = opencli
        self._base, self._needs_shell = self._resolve()

    def _resolve(self):
        if self.opencli:
            if os.path.exists(self.opencli):
                return [self.opencli], self.opencli.lower().endswith(('.cmd', '.bat'))
            return [self.opencli], False

        appdata = os.environ.get('APPDATA') or os.path.expanduser('~')
        main_js = os.path.join(appdata, 'npm', 'node_modules', '@jackwener', 'opencli',
                               'dist', 'src', 'main.js')
        if os.path.exists(main_js):
            return ['node', main_js], False

        found = shutil.which('opencli') or shutil.which('opencli.cmd')
        if found:
            return [found], found.lower().endswith(('.cmd', '.bat'))

        raise BackendError('找不到 opencli：先 npm i -g @jackwener/opencli')

    @property
    def url(self):
        return (self.eval_js('window.location.href') or '')

    def bind(self):
        """把 Chrome 当前活动标签绑到这个 session（opencli 的 lease 模型）。"""
        return self._run('bind')

    def _run(self, *args, timeout=90):
        cmd = list(self._base) + ['browser', *args, '--session', self.session]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                                  encoding='utf-8', errors='replace', shell=self._needs_shell)
        except subprocess.TimeoutExpired as exc:
            raise BackendError(f'opencli 超时: {" ".join(cmd[:3])}') from exc

        out = (proc.stdout or '').strip()
        payload = None
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith('{'):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if payload is None:
            err = (proc.stderr or out or '').strip()
            raise BackendError(f'opencli 无 JSON 输出（exit {proc.returncode}）: {err[:300]}')
        if payload.get('ok') is False:
            err = payload.get('error') or {}
            raise BackendError(f'opencli 报错: {err.get("code")}: {err.get("message")}')
        return payload.get('data')

    def eval_js(self, js, *args):
        if args:
            js = '(' + js + ')(...' + json.dumps(list(args)) + ')'
        return self._run('eval', js)

    def click(self, selector, index=0):
        # 三条 opencli 的坑（都是实测摔出来的）：
        # 1) native input（browser click）要求「可见的浏览器页」，automation 窗口被
        #    最小化就报 "Native input requires a visible browser page"；
        # 2) eval 的 JS 里出现双引号时会被它内部拆坏（missing ) after argument
        #    list），所以整段 JS 只用单引号；
        # 3) 太长/带花括号对象字面量也容易被拆，所以用最短写法、只回 {ok:true}。
        js = (
            "(() => { const els=[...document.querySelectorAll('" + selector + "')];"
            " const el=els[" + str(index) + "]; if(!el) return {ok:false};"
            " ['mousedown','mouseup','click'].forEach(t=>el.dispatchEvent("
            "new MouseEvent(t,{bubbles:true}))); return {ok:true}; })()"
        )
        result = self.eval_js(js)
        if isinstance(result, str):
            return {'ok': result.lower() == 'ok'}
        return result

    def fill(self, selector, text):
        quoted = "'" + text.replace('\\', '\\\\').replace("'", "\\'") + "'"
        js = (
            "(() => { const el=document.querySelector('" + selector + "');"
            " if(!el) return {ok:false}; el.focus(); el.value=" + quoted + ";"
            " el.dispatchEvent(new Event('input',{bubbles:true}));"
            " el.dispatchEvent(new Event('change',{bubbles:true}));"
            " return {ok:true}; })()"
        )
        result = self.eval_js(js)
        if isinstance(result, str):
            return {'ok': result.lower() == 'ok'}
        return result

    def wait(self, ms):
        import time
        time.sleep(ms / 1000.0)
