#!/usr/bin/env python3
"""多账号（多 Chrome profile）管理。

每个账号 = ~/.xuetangx-profiles/<名字> 一个独立的 Chrome 用户数据目录，
登录态互不干扰。切换账号的实质是：关掉当前 profile 的 Chrome，用新 profile 起一个。

用法：
  python scripts/accounts.py list
  python scripts/accounts.py add 小号A
  python scripts/accounts.py use 小号A
  python scripts/accounts.py current
  python scripts/accounts.py profile          # 打印当前账号的 profile 路径
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402


def list_accounts():
    cfg = config.load()
    root = cfg['accounts_dir']
    names = []
    if os.path.isdir(root):
        names = sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)))
    for extra in (cfg.get('profile_overrides') or {}):
        if extra not in names:
            names.insert(0, extra)
    if 'default' not in names:
        names.insert(0, 'default')
    return names


def profile_dir(name=None):
    cfg = config.load()
    name = name or cfg.get('account') or 'default'
    return (cfg.get('profile_overrides') or {}).get(name) or os.path.join(cfg['accounts_dir'], name)


def add(name):
    path = profile_dir(name)
    os.makedirs(path, exist_ok=True)
    return path


def ensure_profile(name=None):
    path = profile_dir(name)
    os.makedirs(path, exist_ok=True)
    return path


def kill_chrome(profile):
    """只杀用这个 profile 起的 Chrome，不动用户自己的浏览器。"""
    key = os.path.basename(profile.rstrip('\\/')) or profile
    ps = (
        "$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -like '*" + key + "*' }; "
        "$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
        "$p.Count"
    )
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                             capture_output=True, text=True, timeout=30)
        return (out.stdout or '').strip()
    except Exception as exc:
        return f'err: {exc}'


def cmd_list():
    cfg = config.load()
    cur = cfg.get('account', 'default')
    print(f"账号目录: {cfg['accounts_dir']}")
    for n in list_accounts():
        mark = '  ← 当前' if n == cur else ''
        size = ''
        p = profile_dir(n)
        if os.path.isdir(p):
            try:
                size = f"（{len(os.listdir(p))} 项）"
            except OSError:
                pass
        print(f"  - {n}{size}{mark}")
    return 0


def cmd_add(name):
    path = add(name)
    print(f'✓ 已创建账号 {name}: {path}')
    print(f'  切过去: python scripts/accounts.py use {name}')
    return 0


def cmd_use(name):
    cfg = config.load()
    accounts = set(list_accounts())
    if name not in accounts and not os.path.isdir(profile_dir(name)):
        print(f'✗ 没有这个账号: {name}（先 accounts.py add {name}）')
        return 1
    old = cfg.get('account', 'default')
    old_profile = profile_dir(old)
    killed = kill_chrome(old_profile)
    config.set_value('account', name)
    ensure_profile(name)
    print(f'✓ 当前账号: {old} → {name}')
    print(f'  （关掉了 {killed} 个旧 profile 的 Chrome 进程）')
    print(f'  重新启动 Chrome 后，在新窗口里登录这个账号：xuetangx.bat browser')
    return 0


def cmd_current():
    cfg = config.load()
    name = cfg.get('account', 'default')
    print(f'{name}')
    print(f'profile: {profile_dir(name)}')
    return 0


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    args = sys.argv[1:]
    if not args or args[0] in ('list', 'ls'):
        return cmd_list()
    if args[0] == 'add' and len(args) > 1:
        return cmd_add(args[1])
    if args[0] == 'use' and len(args) > 1:
        return cmd_use(args[1])
    if args[0] == 'current':
        return cmd_current()
    if args[0] == 'profile':
        print(ensure_profile())
        return 0
    print(__doc__)
    return 1


if __name__ == '__main__':
    sys.exit(main())
