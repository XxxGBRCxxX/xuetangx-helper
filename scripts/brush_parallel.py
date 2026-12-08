#!/usr/bin/env python3
"""并发刷视频：多个 tab 同时给不同视频发心跳，把「5 秒/次」的限流摊到多条线上。

原理（实测出来的）：
* 服务端按**真实经过的时间**累计观看进度（把 ts 改大没用，实验 6 次 × 30s 只涨了 4.7pp）；
* 单个视频之间 ≥5 秒一次心跳（否则 429 "Expected available in 5.0 seconds"）；
* 但限流不是按用户/全局的 —— 两个视频交替发（各自间隔 5.4s）全部 200。
  所以 N 个 tab 并发，总耗时大约摊到 1/N。

用法：
  python scripts/brush_parallel.py --workers 6
  python scripts/brush_parallel.py --workers 4 --limit 3 --dry-run
"""
import argparse
import random
import sys
import time
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import PlaywrightBackend, ensure_temp_dir  # noqa: E402
from extract_course import extract_course_info  # noqa: E402
from heartbeat import get_course_base, open_video  # noqa: E402

HB_JS = r'''async (body) => {
    const resp = await fetch('/video-log/heartbeat/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/x-www-form-urlencoded',
            'X-CSRFToken': (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || ''
        },
        body: new URLSearchParams(body)
    });
    return {status: resp.status, body: (await resp.text()).slice(0, 120)};
}'''


class Worker:
    def __init__(self, page, video_id, name, duration, progress, slot=0):
        self.page = page
        self.vid = video_id
        self.name = name
        self.duration = duration
        self.start_progress = progress
        self.total = max(2, int(round(duration * (1.0 - progress) / 5.0)) + 2)
        self.sent = 0
        self.failed = 0
        self.ok = 0
        self.retry = 0
        self.slot = slot

    def body(self, info, ts0):
        frac = min(1.0, self.start_progress + (1.0 - self.start_progress) * self.sent / max(1, self.total - 1))
        return {
            'cc': info['cc'], 'k': info['user_id'],
            'et': 'play' if self.sent == 0 else ('ended' if self.sent == self.total - 1 else 'heartbeat'),
            'c': info['course_id'], 'v': self.vid,
            'classroomid': info['classroomid'], 'sign': info['sign'],
            'sp': 1, 'cp': round(self.duration * frac, 3), 'tp': self.duration,
            'ts': ts0 + self.sent * 5000, 'sq': self.sent + 1,
            'g': 0, 'ls': 0, 'sd': 0, 'sk': random.randint(1, 10),
            'pt': 0, 'xt': 0, 'ppt': 0, 'sl': 0,
        }

    @property
    def done(self):
        return self.sent >= self.total


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ensure_temp_dir()

    ap = argparse.ArgumentParser(description='并发刷视频')
    ap.add_argument('--port', type=int, default=9223)
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--limit', type=int, default=None, help='只刷前 N 个未完成视频')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    backend = PlaywrightBackend.attach(args.port)
    main_page = backend.page
    info = extract_course_info(main_page)
    base = get_course_base(main_page)
    sched = info.get('schedules') or {}
    if not base:
        print('✗ 拿不到课程前缀')
        return 1

    def prog(v):
        try:
            return float(sched.get(str(v), 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    pending = [v for v in info['videos'] if prog(v['id']) < 0.999]
    if args.limit:
        pending = pending[:args.limit]
    print(f'课程进度 {info.get("total_schedule")}%  未完成视频 {len(pending)} 个')

    if args.dry_run:
        for v in pending[:10]:
            print(f"  {v['id']}  {prog(v['id'])*100:5.1f}%  {v['name'][:30]}")
        print(f'  …共 {len(pending)} 个')
        return 0

    ctx = main_page.context
    pages = [main_page]
    for _ in range(args.workers - 1):
        pages.append(ctx.new_page())
    print(f'用 {len(pages)} 个标签页并发')

    ts0 = int(time.time() * 1000)
    queue = list(pending)
    active = []
    finished = []
    # 每只 worker 每 N 个 tick 发一次，所以节拍 = 5.2/N，各自动间隔恰好 5.2s。
    # 不要在这里给 step 加下限：加了会让每只间隔变成 N×step，越并发越慢。
    step = 5.2 / max(1, len(pages))
    print(f'  节拍 {step:.2f}s（{len(pages)} 个并发，每个视频间隔 5.2s，约 {len(pages)/5.2:.2f} 次/秒）')

    def start_next(w_page, slot=0):
        if not queue:
            return None
        v = queue.pop(0)
        p0 = prog(v['id'])
        d = open_video(w_page, base, v['id'])
        if not d:
            print(f"  x {v['id']} 读不到时长，跳过")
            finished.append((v['id'], 'no-duration'))
            return start_next(w_page, slot)
        w = Worker(w_page, v['id'], v.get('name', ''), d, p0, slot=slot)
        print(f"  ▸ 开始 {v['id']}  {p0*100:4.1f}%→100%  需 {w.total} 次  {w.name[:22]}")
        return w

    for idx, p in enumerate(pages):
        w = start_next(p, idx)
        if w:
            active.append(w)

    tick = 0
    while active:
        for w in list(active):
            # 每个 worker 只在自己的 tick 上发，保证各自动间隔 = 5.2s
            if tick % max(1, len(pages)) != w.slot:
                continue
            if w.done:
                active.remove(w)
                finished.append((w.vid, f'{w.ok}/{w.total}'))
                print(f"  ✓ {w.vid} 完成（{w.ok}/{w.total} 次成功）")
                nw = start_next(w.page, w.slot)
                if nw:
                    active.append(nw)
                elif w.page is not main_page:
                    # 主标签页留着，别把课程页关掉
                    try:
                        w.page.close()
                    except Exception:
                        pass
                continue
            res = w.page.evaluate(HB_JS, w.body(info, ts0))
            status = res.get('status') if isinstance(res, dict) else None
            if status == 200:
                w.ok += 1
                w.retry = 0
                w.sent += 1
            else:
                w.failed += 1
                w.retry += 1
                # 失败不推进 sent：同一 tick 下次再发，避免"次数跑完但进度没到"
                if status == 429:
                    time.sleep(2.5)
                if w.retry > 4:
                    print(f"  x {w.vid} 同一 tick 连续失败 4 次（{res.get('body')}），放弃整个视频")
                    active.remove(w)
                    finished.append((w.vid, 'failed'))
                    continue
                if w.failed > 40:
                    print(f"  x {w.vid} 累计失败 {w.failed} 次，放弃")
                    active.remove(w)
                    finished.append((w.vid, 'failed'))
                    continue
        time.sleep(step)
        tick += 1

    print(f'\n完成：{len(finished)} 个')
    for vid, note in finished:
        print(f'  {vid}: {note}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
