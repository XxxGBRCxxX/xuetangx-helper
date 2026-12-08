#!/usr/bin/env python3
"""把 OpenCLI 的 Browser Bridge 扩展装进正在运行的 Chrome。

为什么需要这个脚本：

* Chrome 137 起 ``--load-extension`` 命令行开关被移除（Chrome 158 实测静默忽略）；
* ``HKCU\\Software\\Google\\Chrome\\Extensions`` 那种外部扩展注册表对非商店扩展
  也不再买账；
* 唯一稳定的程序化方式是用 CDP 的 ``Extensions.loadUnpacked``，前提是 Chrome
  带 ``--enable-unsafe-extension-debugging`` 启动。

用法（start_chrome.bat 已经替你调它）：

  .venv\\Scripts\\python.exe scripts\\load_extension.py
  .venv\\Scripts\\python.exe scripts\\load_extension.py --port 9223 --path .opencli-extension

没装扩展也能用 homework.py —— 默认的 playwright 后端不需要扩展，这条只是给
``--backend opencli`` 用的。
"""
import argparse
import os
import sys
import time

DEFAULT_EXT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           '.opencli-extension')


def wait_port(port, timeout=45.0):
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=2)
            return True
        except Exception:
            time.sleep(1.0)
    return False


def load(port, ext_path):
    from playwright.sync_api import sync_playwright

    from hw_backend import ensure_temp_dir
    ensure_temp_dir()

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{port}')
        session = browser.new_browser_cdp_session()
        try:
            result = session.send('Extensions.loadUnpacked', {'path': ext_path})
            return result.get('id')
        except Exception as exc:  # 已经加载过时扩展会拒绝
            msg = str(exc)
            if 'already' in msg.lower() or 'loaded' in msg.lower():
                return None
            raise
        finally:
            browser.close()


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description='给 Chrome 装 OpenCLI Browser Bridge 扩展')
    parser.add_argument('--port', type=int, default=9223)
    parser.add_argument('--path', default=DEFAULT_EXT)
    parser.add_argument('--wait', action='store_true', help='等端口起来（最多 45 秒）')
    args = parser.parse_args()

    if not os.path.isdir(args.path):
        print(f'✗ 扩展目录不存在：{args.path}')
        print('  先 git clone https://github.com/jackwener/opencli，把 extension/ 复制过来')
        return 1

    if args.wait and not wait_port(args.port):
        print(f'✗ {args.port} 端口没起来：先启动 Chrome')
        return 1

    try:
        ext_id = load(args.port, args.path)
    except Exception as exc:
        print(f'✗ 加载扩展失败：{exc}')
        print('  确认 Chrome 是用 --enable-unsafe-extension-debugging 启动的')
        return 1

    if ext_id:
        print(f'✓ 扩展已加载：{ext_id}')
    else:
        print('✓ 扩展本来就在（或已加载过）')
    print('  验证：opencli doctor 里的 extensionConnected 应为 true')
    return 0


if __name__ == '__main__':
    sys.exit(main())
