#!/usr/bin/env python3
"""
视频心跳注入
通用化：cc/user_id/course_id/classroomid/sign 都从页面动态提取

批量刷视频时必须逐个 goto 到 /video/{id}：视频时长（duration）只能从当前页的
<video> 元素读，原来那版只读一次、拿同一个时长给所有视频发心跳，除了当前打开的
那一个，其它心跳全是错的。
"""
import re
import time
import random


def get_course_base(page):
    """从当前 URL 抠出课程前缀：https://www.xuetangx.com/learn/space/{sign}/{sign}/{classroomid}"""
    m = re.match(r'(https://www\.xuetangx\.com/learn/space/[^/]+/[^/]+/[^/]+)', page.url or '')
    return m.group(1) if m else None


def lesson_url(base, kind, lesson_id):
    """kind: video / article / discuss"""
    return f'{base}/{kind}/{lesson_id}'


def open_video(page, base, video_id, timeout_ms=20000):
    """打开某个视频页并等 <video> 的 duration 就绪，返回秒数（读不到返回 0）。"""
    page.goto(lesson_url(base, 'video', video_id), wait_until='domcontentloaded', timeout=60000)
    deadline = time.time() + timeout_ms / 1000.0
    while time.time() < deadline:
        duration = page.evaluate(
            "() => { const v = document.querySelector('video');"
            " return v && isFinite(v.duration) ? v.duration : 0; }"
        )
        if duration and duration > 0:
            return float(duration)
        page.wait_for_timeout(500)
    return 0.0

def inject_heartbeat(page, video_id, duration, cc, user_id, course_id, classroomid, sign, delay=None,
                     retry_wait=5.5, max_retry=3, count=80, progress_start=0.0, ts_step=5000):
    """注入单个视频的心跳序列
    
    参数：
        page: playwright page
        video_id: 视频ID（int）
        duration: 视频时长（秒，float）
        cc: 客户端指纹（32位hex，从cookie cna=读取）
        user_id: 用户ID（从cookie k=读取）
        course_id: 课程ID（从Vue读取）
        classroomid: 课堂ID（从Vue读取）
        sign: 课程签名（从Vue或URL读取）
    
    返回：True成功，False失败

    delay: 每次心跳之间的实际等待秒数。None 用原来的 0.05~0.15s；
           服务端的 ts 是每次 +5000ms，真发送间隔却只有零点几秒，容易被判机器人
           （README 里实测 0.5s 间隔就会被拦），所以默认给 1.0s 更稳。
    """
    timestamp = int(time.time() * 1000)  # 当前时间戳ms
    if delay is None:
        delay = 5.2  # 服务端限流 5s，实测 0.8s 直接 429

    # 服务端按「上报的时间」累计进度：从当前已看位置出发，跑到 duration
    start_cp = round(duration * max(0.0, min(progress_start, 0.999)), 3)
    span = duration - start_cp
    last = max(1, count - 1)

    i = 0
    attempt = 0
    while i < count:
        # 事件类型：play -> heartbeat -> ended
        if i == 0:
            et = 'play'
        elif i == last:
            et = 'ended'
        else:
            et = 'heartbeat'

        # 当前播放位置：从已看位置线性递增到 duration
        cp = round(start_cp + span * i / last, 3)

        # 时间戳：每次加 ts_step 毫秒（默认 5000）
        ts = timestamp + (i * ts_step)

        # 序号
        sq = i + 1
        
        # 构造请求体
        body = {
            'cc': cc,
            'k': user_id,
            'et': et,
            'c': course_id,
            'v': video_id,
            'classroomid': classroomid,
            'sign': sign,
            'sp': 1,
            'cp': cp,
            'tp': duration,
            'ts': ts,
            'sq': sq,
            'g': 0,
            'ls': 0,
            'sd': 0,
            'sk': random.randint(1, 10),
            'pt': 0,
            'xt': 0,
            'ppt': 0,
            'sl': 0,
        }
        
        # 通过fetch发送
        result = page.evaluate('''async (body) => {
            try {
                const resp = await fetch('/video-log/heartbeat/', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/x-www-form-urlencoded',
                        'X-CSRFToken': document.cookie.match(/csrftoken=([^;]+)/)?.[1] || '',
                    },
                    body: new URLSearchParams(body),
                });
                const txt = await resp.text();
                return {status: resp.status, ok: resp.ok, body: txt.slice(0, 300)};
            } catch (e) {
                return {error: e.message};
            }
        }''', body)

        if result.get('status') == 429:
            # 服务端限流：'Expected available in 5.0 seconds' —— 这个接口要求每次间隔 >=5s
            time.sleep(retry_wait)
            attempt += 1
            if attempt > max_retry:
                print(f"    ! 429 限流重试 {max_retry} 次仍失败，放弃这个视频")
                return False
            continue

        if not result.get('ok'):
            print(f"    ! 心跳被拒: {result.get('status')} {result.get('body') or result.get('error')}")
            return False
        
        # 间隔必须 >= 5s（服务端 429 限流），加一点抖动
        time.sleep(delay * (0.95 + random.random() * 0.12))
        i += 1
        if count >= 20 and i % 20 == 0:
            print(f"    · 心跳 {i}/80")

    return True

def batch_inject(page, videos_info, course_info, base=None, probe_only=False, limit=None, hb_delay=None,
                 schedules=None, ts_step=5000, count_override=None):
    """批量处理视频：逐个打开 /video/{id}，读时长，再注入心跳。

    原来那版只读一次当前页的 <video> 时长，拿同一个值给所有视频发心跳 —— 除了
    当前打开的那一个，其它心跳的 cp/tp 全是错的。这里必须逐个 goto。

    参数：
        page: playwright page（停在课程任意一页即可）
        videos_info: [{id, name}]
        course_info: extract_course_info() 返回的字典
        base: 课程前缀 URL，None 时从当前页 URL 抠
        probe_only: 只打开页面读时长，不发心跳
        limit: 只处理前 N 个（调试用）

    返回：{success: [...], failed: [...], durations: {id: 秒}}
    """
    cc = course_info['cc']
    user_id = course_info['user_id']
    course_id = course_info['course_id']
    classroomid = course_info['classroomid']
    sign = course_info['sign']

    if base is None:
        base = get_course_base(page)
    if not base:
        raise ValueError('拿不到课程 URL 前缀：先把 Chrome 停在课程页面再跑')

    targets = videos_info[:limit] if limit else videos_info
    success = []
    failed = []
    durations = {}

    for idx, v in enumerate(targets, 1):
        video_id = v['id']
        name = v.get('name', '')
        duration = open_video(page, base, video_id)
        durations[video_id] = duration

        if not duration:
            failed.append({'id': video_id, 'name': name, 'reason': 'duration not ready'})
            print(f"  x [{idx}/{len(targets)}] {video_id}: {name} (读不到时长)")
            continue

        if probe_only:
            success.append({'id': video_id, 'name': name, 'duration': duration})
            print(f"  . [{idx}/{len(targets)}] {video_id}: {name} -- {duration:.0f}s")
            continue

        import math
        progress = 0.0
        if schedules:
            try:
                progress = float(schedules.get(str(video_id), 0) or 0)
            except (TypeError, ValueError):
                progress = 0.0
        if count_override:
            count = count_override
        else:
            # 服务端按上报时间累计：剩余秒数 / 每次心跳代表多少秒
            # 服务端按真实经过的时间记账：一次心跳约等于 delay 秒的观看
            step_s = max(1.0, hb_delay or 5.2)
            count = int(math.ceil(duration * (1.0 - progress) / step_s)) + 2
            count = max(8, min(count, 600))
        print(f"      (进度 {progress*100:.1f}% → 心跳 {count} 次 × {ts_step/1000:.0f}s)")
        ok = inject_heartbeat(page, video_id, duration, cc, user_id, course_id, classroomid, sign,
                              delay=hb_delay, count=count, progress_start=progress, ts_step=ts_step)
        if ok:
            success.append({'id': video_id, 'name': name, 'duration': duration})
            print(f"  + [{idx}/{len(targets)}] {video_id}: {name} ({duration:.0f}s)")
        else:
            failed.append({'id': video_id, 'name': name, 'reason': 'inject failed'})
            print(f"  x [{idx}/{len(targets)}] {video_id}: {name}")

    return {'success': success, 'failed': failed, 'durations': durations}
