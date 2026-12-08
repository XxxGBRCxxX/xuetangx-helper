#!/usr/bin/env python3
"""一键启动：起 Chrome（当前账号的 profile）→ 装扩展 → 起 WebUI → 打开面板。

`一键启动.bat` 就是调这个。已经开着的东西会自动复用：
  Chrome 在 9223 上跑着 → 不再起第二个
  WebUI 在 8788 上跑着 → 只打开浏览器

参数：
  --no-browser   不自动打开浏览器
  --no-webui     只起 Chrome，不起面板
  --account NAME 用指定账号的 profile（默认 config.json 里的当前账号）
"""
import argparse
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402
import accounts  # noqa: E402

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

CHROME_CANDIDATES = [
    os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'),
                 r'Google\Chrome\Application\chrome.exe'),
    os.path.join(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'),
                 r'Google\Chrome\Application\chrome.exe'),
    os.path.join(os.environ.get('LocalAppData', ''), r'Google\Chrome\Application\chrome.exe'),
]


def say(msg=''):
    print(msg, flush=True)


def http_ok(url, timeout=2):
    try:
        urllib.request.urlopen(url, timeout=timeout)
        return True
    except Exception:
        return False


def find_chrome():
    for p in CHROME_CANDIDATES:
        if p and os.path.exists(p):
            return p
    return None


def ensure_chrome(cfg=None, account=None, wait=30):
    cfg = cfg or config.load()
    port = cfg['cdp_port']
    if http_ok(f'http://127.0.0.1:{port}/json/version'):
        return True, f'Chrome 已在 {port} 上跑着（账号 {cfg.get("account")}）'

    chrome = find_chrome()
    if not chrome:
        return False, '没找到 Chrome，先装 Google Chrome'

    profile = accounts.ensure_profile(account or cfg.get('account'))
    args = [chrome, f'--remote-debugging-port={port}', f'--user-data-dir={profile}',
            '--no-first-run', '--no-default-browser-check',
            '--enable-unsafe-extension-debugging']
    if cfg.get('mute_audio', True):
        args.append('--mute-audio')
    args.append(cfg['course_url'])
    try:
        subprocess.Popen(['cmd', '/c', 'start', '', *args],
                         creationflags=0x08000000, close_fds=True)
    except Exception as exc:
        return False, f'启动 Chrome 失败：{exc}'

    for _ in range(wait):
        time.sleep(1)
        if http_ok(f'http://127.0.0.1:{port}/json/version'):
            ext = cfg.get('extension_dir')
            loader = os.path.join(SCRIPT_DIR, 'load_extension.py')
            if ext and os.path.isdir(ext) and os.path.exists(loader):
                subprocess.run([sys.executable, loader, '--port', str(port), '--path', ext],
                               capture_output=True)
            return True, f'Chrome 已启动（账号 {os.path.basename(profile)}，首次要在这个窗口登录）'
    return False, 'Chrome 起来了但调试端口没响应'


def open_panel(port, delay=1.5):
    def _open():
        time.sleep(delay)
        webbrowser.open(f'http://127.0.0.1:{port}/')

    threading.Thread(target=_open, daemon=True).start()


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description='一键启动')
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--no-webui', action='store_true')
    ap.add_argument('--no-chrome', action='store_true',
                    help='跳过启动 Chrome（由 bat 里的 start 负责，绕开 python 起不了 Chrome 的环境）')
    ap.add_argument('--account', default=None)
    args = ap.parse_args()

    cfg = config.load()
    say('=' * 52)
    say('  学堂在线 · 刷课工具 一键启动')
    say('=' * 52)

    name = args.account or cfg.get('account') or 'default'
    say(f'账号: {name}')
    say(f'profile: {accounts.ensure_profile(name)}')
    say(f'课程: {cfg["course_url"]}')
    say()

    if args.no_chrome:
        alive = http_ok(f'http://127.0.0.1:{cfg["cdp_port"]}/json/version')
        msg = (f'Chrome 已在 {cfg["cdp_port"]}' if alive else 'Chrome 还没起来（由 bat 负责启动）')
        say(('✓ ' if alive else '! ') + msg)
        ok = alive
    else:
        ok, msg = ensure_chrome(cfg, account=name)
        say(('✓ ' if ok else '✗ ') + msg)
    if not ok and not args.no_chrome:
        return 1

    if '首次' in msg:
        say('  ↳ 在打开的 Chrome 窗口里登录学堂在线，登录一次以后 profile 会记住')

    port = cfg['webui_port']
    if args.no_webui:
        say('（--no-webui：不起面板）')
        return 0 if ok else 1

    if http_ok(f'http://127.0.0.1:{port}/api/status', timeout=3):
        say(f'✓ WebUI 已经在跑: http://127.0.0.1:{port}/')
        if not args.no_browser:
            webbrowser.open(f'http://127.0.0.1:{port}/')
        return 0

    say(f'→ 启动 WebUI: http://127.0.0.1:{port}/')
    if not args.no_browser:
        open_panel(port)
    sys.argv = ['webui']
    import webui  # 延迟导入，避免 --no-webui 时也加载 playwright
    try:
        webui.main()
    except KeyboardInterrupt:
        say('\n面板已退出（正在跑的刷课任务不受影响）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
