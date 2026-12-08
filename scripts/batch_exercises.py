#!/usr/bin/env python3
"""批量做作业：按答案表逐个进作业页 → 选答案 → 提交，并记录每题结果。

答案表格式：{"第3讲作业": "ACD", "第5讲作业": "错", "第16讲作业": "C"}

安全措施：
* 只处理左侧菜单里 `item-type == 作业` 的项；
* 已经完成的（schedules == 1）自动跳过；
* 提交前比对题干前 12 字与抓题时记录的一致，不一致就跳过（防点错位）；
* 每题提交后回读「正确答案 / 我的答案」，把结果写进日志。

用法：
  python scripts/batch_exercises.py --answers .tmp/ex_answers.json --stem-map .tmp/exercises.json
  python scripts/batch_exercises.py --answers .tmp/ex_answers.json --dry-run
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import PlaywrightBackend, ensure_temp_dir  # noqa: E402
import config  # noqa: E402
from extract_course import extract_course_info  # noqa: E402

CLICK_MENU_JS = r'''([keyword]) => {
    const items = [...document.querySelectorAll('.menu-content-item')]
        .filter(e => (e.querySelector('.item-type') || {}).innerText === '作业');
    const el = items.find(e => (((e.querySelector('.item-name') || {}).innerText || '') + (e.innerText || '')).includes(keyword));
    if (!el) return {ok: false, error: 'menu item not found: ' + keyword};
    el.click();
    return {ok: true};
}'''

READ_JS = r'''() => {
    const q = document.querySelector('.question');
    if (!q) return {ok: false, error: 'no question'};
    const titleEl = q.querySelector('.title');
    const stem = q.querySelector('.fuwenben');
    const opts = [...document.querySelectorAll('.answer .answerList span.radio_xtb')]
        .map((el, i) => ({i, cls: el.className || '', letter: (el.innerText || '').trim()}));
    const btn = [...document.querySelectorAll('.btnCon button')].find(b => /提交/.test(b.innerText || ''));
    return {
        ok: true,
        title: titleEl ? titleEl.innerText.trim() : '',
        stem: stem ? stem.innerText.trim() : '',
        options: opts,
        submitDisabled: btn ? /disable/.test(btn.className) : null,
        chances: (document.querySelector('.btnCon .times') || {}).innerText || null,
        answered: !!document.querySelector('.answer .answerList .right, .answer .myanswer'),
        pickedNow: opts.map(o => /active|selected|checked/.test(o.cls)),
    };
}'''

CLICK_OPTION_JS = r'''([idx]) => {
    const els = [...document.querySelectorAll('.answer .answerList span.radio_xtb')];
    const el = els[idx];
    if (!el) return {ok: false};
    ['mousedown', 'mouseup', 'click'].forEach(t => el.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true};
}'''

CLICK_SUBMIT_JS = r'''() => {
    const btn = [...document.querySelectorAll('.btnCon button')].find(b => /提交/.test(b.innerText || ''));
    if (!btn) return {ok: false, error: 'no submit btn'};
    if (/disable/.test(btn.className)) return {ok: false, error: 'disabled'};
    ['mousedown', 'mouseup', 'click'].forEach(t => btn.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true};
}'''

CONFIRM_JS = r'''() => {
    const b = [...document.querySelectorAll('.el-message-box__btns button, .el-dialog__footer button')]
        .find(x => /确定|确认|提交|是/.test(x.innerText || ''));
    if (!b) return {ok: false};
    ['mousedown', 'mouseup', 'click'].forEach(t => b.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true, text: b.innerText.trim()};
}'''

RESULT_JS = r'''() => {
    const a = document.querySelector('.answer');
    const t = a ? a.innerText.replace(/\n{2,}/g, '|') : '';
    const score = (document.querySelector('.question .title') || {}).innerText || '';
    return {answerArea: t.slice(0, 200), questionTitle: score.trim()};
}'''


def letters_for(kind, answer):
    ans = (answer or '').strip()
    if kind == 'judge':
        yes = ans.upper() in {'对', '正确', '√', 'T', 'TRUE', 'A', '1'}
        return [0] if yes else [1]
    return [ord(c) - ord('A') for c in ans.upper() if 'A' <= c <= 'H']


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ensure_temp_dir()

    ap = argparse.ArgumentParser(description='批量做作业')
    ap.add_argument('--port', type=int, default=9223)
    ap.add_argument('--answers', required=True)
    ap.add_argument('--stem-map', default=None, help='抓题时生成的 exercises.json，用于题干校验')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--only', default=None, help='只做一个（讲名）')
    ap.add_argument('--log', default='.tmp/exercise_results.json')
    args = ap.parse_args()

    answers = json.load(open(args.answers, encoding='utf-8'))
    stem_map = {}
    if args.stem_map and os.path.exists(args.stem_map):
        for item in json.load(open(args.stem_map, encoding='utf-8')):
            q = (item.get('questions') or [{}])[0]
            stem_map[item['name']] = (q.get('stem') or '').strip()

    backend = PlaywrightBackend.attach(args.port, new_tab=True)
    page = backend.page
    if '/learn/space/' not in (page.url or ''):
        page.goto(config.load()['course_url'], wait_until='domcontentloaded', timeout=60000)
        page.wait_for_timeout(6000)
    info = extract_course_info(page)
    sched = info.get('schedules') or {}
    name_to_id = {}
    # 菜单项与 lesson id 的对应：用点击后 URL 里的数字，先建个粗略映射给跳过判断用
    print(f'课程进度 {info.get("total_schedule")}%')

    results = []
    for i, (name, ans) in enumerate(answers.items(), 1):
        if args.only and args.only != name:
            continue
        res = backend.eval_js(CLICK_MENU_JS, name)
        if not (isinstance(res, dict) and res.get('ok')):
            print(f'x [{i}] {name}: 进不去 {res}')
            continue
        page.wait_for_timeout(3800)
        ex_id = (page.url.rstrip('/').split('/')[-1] or '')
        cur = backend.eval_js(READ_JS)
        if not (isinstance(cur, dict) and cur.get('ok')):
            print(f'x [{i}] {name}: 读不到题目')
            continue

        if cur.get('answered'):
            print(f'・ [{i}] {name}: 已经做过，跳过')
            results.append({'name': name, 'status': 'already', 'id': ex_id})
            continue

        expect = stem_map.get(name)
        if expect and expect[:12] not in (cur['stem'] or ''):
            print(f'x [{i}] {name}: 题干对不上（页面是 {cur["stem"][:16]}…），跳过')
            results.append({'name': name, 'status': 'mismatch', 'id': ex_id})
            continue

        kind = 'judge' if '判断' in cur['title'] else ('multi' if '多选' in cur['title'] else 'single')
        picked = letters_for(kind, ans)
        letters = ''.join(chr(65 + i) for i in picked)
        print(f'・ [{i}] {name} ({kind}): 答 {ans} → {letters}  {cur["stem"][:26]}')

        if args.dry_run:
            results.append({'name': name, 'status': 'dry', 'answer': ans})
            continue

        for idx in picked:
            backend.eval_js(CLICK_OPTION_JS, idx)
            page.wait_for_timeout(300)
        sub = backend.eval_js(CLICK_SUBMIT_JS)
        if not (isinstance(sub, dict) and sub.get('ok')):
            print(f'   x 提交失败 {sub}')
            results.append({'name': name, 'status': 'submit_fail', 'detail': sub, 'answer': ans})
            continue
        page.wait_for_timeout(1200)
        conf = backend.eval_js(CONFIRM_JS)
        if isinstance(conf, dict) and conf.get('ok'):
            print(f'   确认弹窗: {conf.get("text")}')
            page.wait_for_timeout(2000)
        page.wait_for_timeout(1200)
        after = backend.eval_js(RESULT_JS)
        print(f'   结果: {(after.get("answerArea") or "")[:60]}')
        results.append({'name': name, 'status': 'submitted', 'answer': ans,
                        'letters': letters, 'id': ex_id, 'after': after.get('answerArea')})

    json.dump(results, open(args.log, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    done = sum(1 for r in results if r.get('status') == 'submitted')
    print(f'\n提交 {done} 个，明细见 {args.log}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
