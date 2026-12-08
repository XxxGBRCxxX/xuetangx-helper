#!/usr/bin/env python3
"""把课程里所有作业的题目抓下来，存成 JSON，方便一条条给答案。

只读不点选项、不提交。逐个点左侧「作业 xxx」进入，读题干/选项/提交机会。

用法：
  python scripts/collect_exercises.py -o .tmp/exercises.json
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import PlaywrightBackend, ensure_temp_dir  # noqa: E402
import config  # noqa: E402

CLICK_MENU_JS = r'''([keyword]) => {
    const items = [...document.querySelectorAll('.menu-content-item')]
        .filter(e => (e.querySelector('.item-type') || {}).innerText === '作业');
    const el = items.find(e => ((e.querySelector('.item-name') || {}).innerText || '').includes(keyword));
    if (!el) return {ok: false, error: 'menu item not found: ' + keyword};
    el.click();
    return {ok: true};
}'''

READ_JS = r'''() => {
    const q = document.querySelector('.question');
    if (!q) return {ok: false};
    const titleEl = q.querySelector('.title');
    const stem = q.querySelector('.fuwenben');
    const opts = [...document.querySelectorAll('.answer .answerList span.radio_xtb')]
        .map((el, i) => ({i, letter: (el.innerText || '').trim(), cls: el.className || ''}));
    const times = document.querySelector('.btnCon .times');
    const prog = (document.querySelector('.progress-header-btn, .progress') || {}).innerText || '';
    return {
        ok: true,
        title: titleEl ? titleEl.innerText.trim() : '',
        stem: stem ? stem.innerText.trim() : '',
        options: opts,
        chances: times ? times.innerText.trim() : null,
        progressText: prog.trim().slice(0, 40),
        pageText: (q.innerText || '').replace(/\n{2,}/g, '\n'),
    };
}'''

NEXT_JS = r'''() => {
    const arrows = [...document.querySelectorAll('.el-icon-arrow-right, .next, [class*=next]')];
    const el = arrows.find(a => a.offsetParent !== null);
    if (!el) return {ok: false, error: 'no next arrow'};
    el.click();
    return {ok: true};
}'''


def menu_items(backend):
    return backend.eval_js("""() => [...document.querySelectorAll('.menu-content-item')].map((e, i) => {
        const t = e.querySelector('.item-type'); const n = e.querySelector('.item-name');
        return {i, type: t ? t.innerText.trim() : '', name: n ? n.innerText.trim() : (e.innerText||'').trim().slice(0,30)};
    })""")


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ensure_temp_dir()

    ap = argparse.ArgumentParser(description='抓取作业题目')
    ap.add_argument('--port', type=int, default=9223)
    ap.add_argument('-o', '--out', default='.tmp/exercises.json')
    ap.add_argument('--max-questions', type=int, default=6, help='单个作业最多翻几题')
    args = ap.parse_args()

    backend = PlaywrightBackend.attach(args.port, new_tab=True)
    page = backend.page
    if '/learn/space/' not in (page.url or ''):
        page.goto(config.load()['course_url'], wait_until='domcontentloaded', timeout=60000)
        page.wait_for_timeout(6000)
    items = menu_items(backend)
    homework = [x for x in items if x['type'] == '作业']
    print(f'找到 {len(homework)} 个作业')

    results = []
    for idx, hw in enumerate(homework, 1):
        res = backend.eval_js(CLICK_MENU_JS, hw['name'])
        if not (isinstance(res, dict) and res.get('ok')):
            print(f'  x [{idx}/{len(homework)}] {hw["name"]}: {res}')
            continue
        page.wait_for_timeout(3800)

        qs = []
        for _ in range(args.max_questions):
            info = backend.eval_js(READ_JS)
            if not (isinstance(info, dict) and info.get('ok')):
                break
            qs.append({k: info.get(k) for k in ('title', 'stem', 'options', 'chances', 'progressText', 'pageText')})
            m = re.search(r'(\d+)\s*/\s*(\d+)', info.get('progressText') or '')
            if not m or int(m.group(1)) >= int(m.group(2)):
                break
            nxt = backend.eval_js(NEXT_JS)
            if not (isinstance(nxt, dict) and nxt.get('ok')):
                break
            page.wait_for_timeout(1500)

        results.append({'name': hw['name'], 'url': page.url, 'questions': qs})
        first = qs[0]['title'] if qs else '?'
        print(f'  + [{idx}/{len(homework)}] {hw["name"]}: {len(qs)} 题  首题 {first}')

    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    total_q = sum(len(r['questions']) for r in results)
    print(f'\n抓完：{len(results)} 个作业 / {total_q} 题 → {args.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
