#!/usr/bin/env python3
"""看刷课进度：课程总进度 + 视频/图文/讨论各自完成到哪 + 后台日志尾巴。

用法：
  .venv\\Scripts\\python.exe scripts\\status.py
  .venv\\Scripts\\python.exe scripts\\status.py --log .tmp\\brush_videos.log --tail 8

它不点任何东西，只读页面上的 Vue 数据（schedules 每个任务点的 0~1 进度）
和本地日志，随时可以跑，不会打断正在进行的刷课。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import PlaywrightBackend, ensure_temp_dir  # noqa: E402
from extract_course import check_login, extract_course_info  # noqa: E402

KINDS = (('videos', '视频'), ('articles', '图文'), ('discussions', '讨论'))


def pct_of(schedules, lesson_id):
    try:
        return float(schedules.get(str(lesson_id), 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def bar(ratio, width=24):
    filled = int(round(ratio * width))
    return '█' * filled + '·' * (width - filled)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ensure_temp_dir()

    parser = argparse.ArgumentParser(description='查看刷课进度')
    parser.add_argument('--port', type=int, default=9223)
    parser.add_argument('--log', action='append', default=None,
                        help='日志文件（可重复），默认看 .tmp 下两个')
    parser.add_argument('--tail', type=int, default=6, help='每个日志打印最后几行')
    args = parser.parse_args()

    # 用新标签页读：直接 attach 到刷课用的那个 tab 会读到它加载时的旧快照
    backend = PlaywrightBackend.attach(args.port, new_tab=True)
    page = backend.page
    import config as _cfg
    page.goto(_cfg.load()['course_url'], wait_until='domcontentloaded', timeout=60000)
    page.wait_for_timeout(5000)
    print(f'页面: {page.url}')

    if not check_login(page):
        print('✗ 没登录（或者页面不在学堂在线）')
        return 1

    info = extract_course_info(page)
    if not info.get('videos') and not info.get('articles') and not info.get('discussions'):
        print('✗ 页面上读不到课时列表：先点进课程（左侧有目录的那一页）再跑')
        return 1

    schedules = info.get('schedules') or {}
    total = info.get('total_schedule')
    print()
    print(f'课程进度  {total}%   {bar((float(total or 0)) / 100)}')
    print('-' * 46)

    for key, label in KINDS:
        items = info.get(key) or []
        if not items:
            continue
        finished = [i for i in items if pct_of(schedules, i['id']) >= 0.999]
        pending = [i for i in items if pct_of(schedules, i['id']) < 0.999]
        print(f'{label}  {len(finished)}/{len(items)} 完成   {bar(len(finished) / len(items))}')
        for i in pending[:3]:
            p = pct_of(schedules, i['id'])
            print(f'    待做 {i["id"]}  {p*100:5.1f}%  {(i.get("name") or "")[:34]}')
        if len(pending) > 3:
            print(f'    还有 {len(pending) - 3} 个没列出来')

    logs = args.log or [os.path.join('.tmp', 'brush_videos.log'),
                        os.path.join('.tmp', 'brush_discussions2.log')]
    for path in logs:
        if not os.path.exists(path):
            continue
        print()
        print(f'--- {path} ---')
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            lines = [l.rstrip('\n') for l in fh]
        body = [l for l in lines if l.strip()]
        for line in body[-args.tail:]:
            print('  ' + line)
        ok = sum(1 for l in body if l.startswith('  + ['))
        bad = sum(1 for l in body if l.startswith('  x ['))
        done = '完成！' in '\n'.join(body)
        print(f'  (这个日志: 成功 {ok} 个，失败 {bad} 个，{"已结束" if done else "还在跑"})')

    return 0


if __name__ == '__main__':
    sys.exit(main())
