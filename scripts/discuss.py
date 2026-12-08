#!/usr/bin/env python3
"""
讨论区自动复制评论发送
"""
import time

from heartbeat import get_course_base, lesson_url

def post_discussion_comment(page, discussion_id, comment_text):
    """在讨论区发送评论
    
    参数：
        page: playwright page（需先navigate到讨论页面）
        discussion_id: 讨论ID
        comment_text: 评论内容
    
    返回：True成功
    """
    result = page.evaluate('''(commentText) => {
        // 1. 找到textarea并触发focus
        const textarea = document.querySelector('textarea[placeholder="发表你的观点"]');
        if (!textarea) return {ok: false, error: 'textarea not found'};
        
        textarea.focus();
        
        // 2. 设置value并触发Vue input事件
        textarea.value = commentText;
        const ev = new Event('input', {bubbles: true});
        textarea.dispatchEvent(ev);
        
        // 3. 触发change事件（Vue需要）
        const ev2 = new Event('change', {bubbles: true});
        textarea.dispatchEvent(ev2);
        
        return {ok: true};
    }''', comment_text)
    
    if not result.get('ok'):
        return False
    
    # 4. 按Enter发送
    page.keyboard.press('Enter')
    time.sleep(1)
    
    return True

def batch_post_discussions(page, discussions_info, comment_text="已阅", base=None, limit=None):
    """批量发讨论（逐个打开 /discuss/{id} 再发评论）

    参数：
        page: playwright page
        discussions_info: [{id, name}]
        comment_text: 评论内容
        base: 课程前缀 URL，None 时从当前页 URL 抠
        limit: 只处理前 N 个

    返回：{success: [...], failed: [...]}
    """
    if base is None:
        base = get_course_base(page)
    if not base:
        raise ValueError('拿不到课程 URL 前缀：先把 Chrome 停在课程页面再跑')

    targets = discussions_info[:limit] if limit else discussions_info
    success = []
    failed = []

    for idx, d in enumerate(targets, 1):
        discussion_id = d['id']
        name = d.get('name', '')
        try:
            page.goto(lesson_url(base, 'discussion', discussion_id), wait_until='domcontentloaded', timeout=60000)
            page.wait_for_timeout(2000)
            ok = post_discussion_comment(page, discussion_id, comment_text)
            if ok:
                success.append({'id': discussion_id, 'name': name})
                print(f"  + [{idx}/{len(targets)}] {discussion_id}: {name}")
            else:
                failed.append({'id': discussion_id, 'name': name, 'reason': 'send failed'})
                print(f"  x [{idx}/{len(targets)}] {discussion_id}: {name}")
        except Exception as e:
            failed.append({'id': discussion_id, 'name': name, 'reason': str(e)})
            print(f"  x [{idx}/{len(targets)}] {discussion_id}: {name} ({e})")

        time.sleep(1)

    return {'success': success, 'failed': failed}
