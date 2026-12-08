#!/usr/bin/env python3
"""
学银在线全流程刷课
一键执行：视频心跳注入 + 图文标记看完 + 讨论复制评论 + 作业答题（可选）

通用化设计：
- CDP端口自动扫描
- 课程信息自动从页面提取
- 不绑定账号/URL

用法：
  python3 brush_all.py [--cdp-port 9223] [--skip-homework] [--skip-videos]
"""
import sys
import os
import argparse
import time
import json

# 添加当前目录到path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 直接 python 跑时：有些环境 playwright 在 %TEMP% 建目录会 EPERM，指到项目内 .tmp；
# 另外 Windows 控制台默认 GBK，会踩 "can't encode character '\u2713'"。
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TMP = os.path.join(_ROOT, '.tmp')
try:
    os.makedirs(_TMP, exist_ok=True)
    for _k in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[_k] = _TMP
except OSError:
    pass
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from auto_chrome import ensure_chrome, scan_cdp_ports
from extract_course import extract_course_info, check_login, connect_cdp
from heartbeat import batch_inject, get_course_base
from article import batch_mark_articles
from discuss import batch_post_discussions

def main():
    parser = argparse.ArgumentParser(description='学银在线全流程刷课')
    parser.add_argument('--cdp-port', type=int, default=None, help='CDP端口（默认自动扫描）')
    parser.add_argument('--skip-videos', action='store_true', help='跳过视频刷课')
    parser.add_argument('--skip-articles', action='store_true', help='跳过图文任务点')
    parser.add_argument('--skip-discussions', action='store_true', help='跳过讨论区')
    parser.add_argument('--skip-homework', action='store_true', help='跳过作业（需要opencli）')
    parser.add_argument('--comment-text', default='已阅', help='讨论区评论内容')
    parser.add_argument('--dry-run', action='store_true', help='只打印解析结果，不实际执行')
    parser.add_argument('--probe', action='store_true',
                        help='逐个打开视频页读时长（不发心跳），用来验证切换视频是否正常')
    parser.add_argument('--limit', type=int, default=None, help='每类只处理前 N 个（调试用）')
    parser.add_argument('--no-skip-done', action='store_true', help='不跳过已 100% 的任务点')
    parser.add_argument('--hb-delay', type=float, default=None,
                        help='心跳间隔秒数（默认 5.2；服务端限流要求 >=5s，实测 0.8s 直接 429）')
    args = parser.parse_args()
    
    print("=" * 60)
    print("学银在线全流程刷课")
    print("=" * 60)
    
    # 1. 确保Chrome已启动
    port, user_data_dir = ensure_chrome(port=args.cdp_port, auto_start=True)
    if not port:
        print("❌ 无法连接Chrome，请手动启动Chrome --remote-debugging-port=9223")
        sys.exit(1)
    
    print(f"✓ CDP端口: {port}")
    
    # 2. 连接Chrome
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("需要playwright: pip install playwright")
        sys.exit(1)
    
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        # 优先接管已打开学堂在线的那一页，没有再退回第一页/新建页
        page = next((pg for pg in ctx.pages if 'xuetangx.com' in (pg.url or '')), None)
        if page is None:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
        
        # 3. 检查登录
        if not check_login(page):
            print("❌ 未登录，请先登录学银在线")
            sys.exit(1)
        
        print("✓ 已登录")
        
        # 4. 提取课程信息
        info = extract_course_info(page)
        
        print(f"✓ 课程ID: {info['course_id']}")
        print(f"✓ 课堂ID: {info['classroomid']}")
        print(f"✓ 签名: {info['sign']}")
        print(f"✓ 视频数: {len(info['videos'])}")
        print(f"✓ 图文数: {len(info['articles'])}")
        print(f"✓ 讨论数: {len(info['discussions'])}")

        schedules = info.get('schedules') or {}
        if schedules:
            def done(x):
                return float(schedules.get(str(x['id']), 0) or 0) >= 0.999

            if not args.no_skip_done:
                before = (len(info['videos']), len(info['articles']), len(info['discussions']))
                info['videos'] = [v for v in info['videos'] if not done(v)]
                info['articles'] = [a for a in info['articles'] if not done(a)]
                info['discussions'] = [d for d in info['discussions'] if not done(d)]
                after = (len(info['videos']), len(info['articles']), len(info['discussions']))
                print(f"✓ 已完成跳过: 视频 {before[0]-after[0]} / 图文 {before[1]-after[1]} / 讨论 {before[2]-after[2]}"
                      f"（剩 视频{after[0]} 图文{after[1]} 讨论{after[2]}）")
            print(f"✓ 课程总进度: {info.get('total_schedule')}%")
        
        # 课程前缀：/learn/space/{sign}/{sign}/{classroomid}，切换课时要用
        base = get_course_base(page)
        print(f"✓ 课程前缀: {base or '(未识别，切课时会失败)'}")
        
        if args.dry_run and not args.probe:
            print("\n[dry-run] 不执行实际操作（想验证切页面，加 --probe 逐个打开视频页读时长）")
            return
        
        # 5. 刷视频（逐个打开 /video/{id} 再发心跳）
        if not args.skip_videos and info['videos']:
            print(f"\n{'='*40}")
            print(f"开始处理视频（{len(info['videos'])}个，按各自剩余时长算心跳次数）")
            print('='*40)
            
            result = batch_inject(page, info['videos'], info, base=base,
                                  probe_only=args.probe, limit=args.limit,
                                  hb_delay=None if args.dry_run else args.hb_delay,
                                  schedules=info.get('schedules') or {})
            if args.probe:
                print(f"\n探测结果: 读到时长 {len(result['success'])} 个，失败 {len(result['failed'])} 个")
                return
            print(f"\n视频结果: 成功{len(result['success'])}个，失败{len(result['failed'])}个")
        
        # 6. 刷图文
        if not args.skip_articles and info['articles']:
            print(f"\n{'='*40}")
            print(f"开始刷图文（{len(info['articles'])}个）")
            print('='*40)
            
            result = batch_mark_articles(page, info['articles'], base=base, limit=args.limit)
            print(f"\n图文结果: 成功{len(result['success'])}个，失败{len(result['failed'])}个")
        
        # 7. 刷讨论
        if not args.skip_discussions and info['discussions']:
            print(f"\n{'='*40}")
            print(f"开始刷讨论（{len(info['discussions'])}个）")
            print('='*40)
            
            result = batch_post_discussions(page, info['discussions'], args.comment_text,
                                           base=base, limit=args.limit)
            print(f"\n讨论结果: 成功{len(result['success'])}个，失败{len(result['failed'])}个")
        
        # 8. 作业（可选）
        if not args.skip_homework:
            print(f"\n{'='*40}")
            print("作业答题是独立脚本：python scripts/homework.py --dry-run 先看能不能读到题")
            print("Windows 上就是 homework.bat，参数一样（--mode json / --answers）")
            print('='*40)
        
        # 9. 最终报告
        print(f"\n{'='*60}")
        print("完成！")
        print('='*60)

if __name__ == '__main__':
    main()
