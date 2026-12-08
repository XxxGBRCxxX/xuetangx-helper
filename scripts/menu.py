#!/usr/bin/env python3
"""学堂在线一体化菜单：视频 / 图文 / 讨论 / 作业 / 期末考试 / 进度。

由 xuetangx.bat 调起（bat 只负责 chcp、TEMP 和 python 路径）。
每一项都是独立子进程，互不影响；Ctrl+C 只会中断当前这一项。
"""
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'scripts')
PY = sys.executable

sys.path.insert(0, SCRIPTS)
import config  # noqa: E402
import boot  # noqa: E402

CFG = config.load()
PORT = CFG['cdp_port']
COURSE_URL = CFG['course_url']


def say(msg=''):
    print(msg, flush=True)


def cdp_alive():
    try:
        urllib.request.urlopen(f'http://127.0.0.1:{PORT}/json/version', timeout=2)
        return True
    except Exception:
        return False


def _unused_find_chrome():
    for p in []:
        if p and os.path.exists(p):
            return p
    return None


def ensure_chrome():
    """起/复用 Chrome（统一走 boot.py）。"""
    return boot.ensure_chrome(config.load())


def run_script(name, *args, interactive=True):
    path = os.path.join(SCRIPTS, name)
    if not os.path.exists(path):
        say(f'！找不到 {name}')
        return 1
    cmd = [PY, '-u', path, *[str(a) for a in args]]
    env = dict(os.environ)
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    if interactive:
        return subprocess.call(cmd, env=env)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
    print(proc.stdout[-4000:] if proc.stdout else '')
    if proc.returncode:
        print(proc.stderr[-1500:] if proc.stderr else '')
    return proc.returncode


def guard_chrome():
    ok, msg = ensure_chrome()
    say(('✓ ' if ok else '✗ ') + msg)
    return ok


def action_browser():
    guard_chrome()


def action_status():
    if not guard_chrome():
        return
    run_script('status.py')


def action_videos():
    if not guard_chrome():
        return
    raw = input('并发标签页数量（回车=6）: ').strip() or '6'
    try:
        n = max(1, min(int(raw), 12))
    except ValueError:
        n = 6
    say(f'用 {n} 个标签页并发刷视频，Ctrl+C 可中断当前任务')
    run_script('brush_parallel.py', '--workers', n)


def action_article():
    if not guard_chrome():
        return
    run_script('brush_all.py', '--skip-videos', '--skip-discussions', '--skip-homework')


def action_discuss():
    if not guard_chrome():
        return
    text = input('评论内容（回车=已阅）: ').strip() or '已阅'
    run_script('brush_all.py', '--skip-videos', '--skip-articles', '--skip-homework',
               '--comment-text', text)


def action_homework():
    if not guard_chrome():
        return
    answers = os.path.join(ROOT, '.tmp', 'ex_answers.json')
    stem_map = os.path.join(ROOT, '.tmp', 'exercises.json')
    if not os.path.exists(answers):
        say(f'！缺少答案表 {answers}')
        say('  可以先抓题：python scripts/collect_exercises.py -o .tmp/exercises.json')
        return
    mode = input('1=只抓题  2=按答案表提交（回车=2）: ').strip() or '2'
    if mode == '1':
        run_script('collect_exercises.py', '-o', stem_map)
        return
    args = ['--answers', answers]
    if os.path.exists(stem_map):
        args += ['--stem-map', stem_map]
    run_script('batch_exercises.py', *args)


def action_exam():
    if not guard_chrome():
        return
    answers = os.path.join(ROOT, '.tmp', 'exam_answers.json')
    say('① 先在浏览器里打开课程页左侧「考试 期末考试」，点「开始答题」进入试卷')
    say('② 确认试卷页已打开（地址是 examination.xuetangx.com/exam/…）')
    if not os.path.exists(answers):
        say(f'！缺少答案表 {answers}')
        return
    mode = input('1=只作答不交卷  2=作答并交卷（回车=1）: ').strip() or '1'
    args = ['--answers', answers]
    if mode == '2':
        args.append('--submit')
    run_script('exam.py', *args)


def action_webui():
    ok, msg = ensure_chrome()
    say(('✓ ' if ok else '! ') + msg)
    say('WebUI: http://127.0.0.1:8788')
    say('（Ctrl+C 只关面板，不会停掉正在跑的刷课任务）')
    run_script('webui.py')


def action_all():
    if not guard_chrome():
        return
    say('=== 1/4 视频 ===')
    run_script('brush_parallel.py', '--workers', '6')
    say('=== 2/4 图文 ===')
    run_script('brush_all.py', '--skip-videos', '--skip-discussions', '--skip-homework')
    say('=== 3/4 讨论 ===')
    run_script('brush_all.py', '--skip-videos', '--skip-articles', '--skip-homework')
    say('=== 4/4 作业 ===')
    answers = os.path.join(ROOT, '.tmp', 'ex_answers.json')
    if os.path.exists(answers):
        run_script('batch_exercises.py', '--answers', answers)
    else:
        say('！跳过作业：没有答案表')
    say('=== 汇总 ===')
    run_script('status.py')


MENU = [
    ('1', '启动 / 复用 Chrome（登录用）', action_browser),
    ('2', '查看课程进度', action_status),
    ('3', '刷视频（多标签页并发）', action_videos),
    ('4', '刷图文', action_article),
    ('5', '刷讨论', action_discuss),
    ('6', '做作业（批量）', action_homework),
    ('7', '期末考试（作答 / 交卷）', action_exam),
    ('8', '一次跑完：视频→图文→讨论→作业', action_all),
    ('9', '启动本地 WebUI（看进度、点按钮）', action_webui),
    ('0', '退出', None),
]


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.makedirs(os.path.join(ROOT, '.tmp'), exist_ok=True)

    while True:
        say()
        say('=' * 46)
        say('  学堂在线 · 体育与社会 刷课工具')
        say('=' * 46)
        for key, label, _ in MENU:
            say(f'  {key}) {label}')
        choice = input('\n选择: ').strip() or '0'
        item = next((m for m in MENU if m[0] == choice), None)
        if not item:
            say('没这个选项')
            continue
        if item[0] == '0':
            say('再见')
            return 0
        try:
            item[2]()
        except KeyboardInterrupt:
            say('\n已中断当前任务')
        except Exception as exc:
            say(f'出错了：{exc}')


if __name__ == '__main__':
    if len(sys.argv) > 1:
        # 支持非交互：menu.py 3 / status / exam ...
        alias = {'browser': '1', 'status': '2', 'video': '3', 'article': '4',
                 'discuss': '5', 'homework': '6', 'exam': '7', 'all': '8', 'webui': '9'}
        key = alias.get(sys.argv[1], sys.argv[1])
        item = next((m for m in MENU if m[0] == key), None)
        if item and item[2]:
            item[2]()
            raise SystemExit(0)
    raise SystemExit(main())
