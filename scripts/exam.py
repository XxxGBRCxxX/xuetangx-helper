#!/usr/bin/env python3
"""期末考试作答：按答案表点选项、校验勾选状态，最后交卷。

试卷页面（examination.xuetangx.com/exam/<id>）结构：
  .exercise-item            每道题
    .item-type              题号 + 题型（单选/多选/判断）
    .item-body h4           题干
    ul li label.el-radio    单选/判断的选项（判断题：value="true" 是"对"，value="false" 是"错"）
    ul li label.el-checkbox 多选选项

用法：
  python scripts/exam.py --answers .tmp/exam_answers.json --dry-run
  python scripts/exam.py --answers .tmp/exam_answers.json            # 作答但不交卷
  python scripts/exam.py --answers .tmp/exam_answers.json --submit   # 作答并交卷
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import PlaywrightBackend, ensure_temp_dir  # noqa: E402

READ_JS = r'''() => {
    const items = [...document.querySelectorAll('.exercise-item')];
    return items.map((it, i) => {
        const type = (it.querySelector('.item-type') || {}).innerText || '';
        const stemEl = it.querySelector('.item-body h4') || it.querySelector('.item-body');
        const radios = [...it.querySelectorAll('label.el-radio')];
        const checks = [...it.querySelectorAll('label.el-checkbox')];
        return {
            n: i + 1,
            type: type.replace(/\s+/g, ' ').trim(),
            stem: stemEl ? stemEl.innerText.replace(/\n{2,}/g, ' ').trim().slice(0, 120) : '',
            radios: radios.map((r, j) => ({
                j,
                value: (r.querySelector('input') || {}).value || '',
                text: (r.innerText || '').trim().slice(0, 30),
                checked: r.classList.contains('is-checked')
            })),
            checks: checks.map((c, j) => ({
                j,
                text: (c.innerText || '').trim().slice(0, 30),
                checked: c.classList.contains('is-checked')
            })),
        };
    });
}'''

PICK_JS = r'''([n, kind, idx]) => {
    const it = [...document.querySelectorAll('.exercise-item')][n - 1];
    if (!it) return {ok: false, error: 'item not found'};
    const sel = kind === 'check' ? 'label.el-checkbox' : 'label.el-radio';
    const el = [...it.querySelectorAll(sel)][idx];
    if (!el) return {ok: false, error: 'option not found'};
    el.scrollIntoView({block: 'center'});
    ['mousedown', 'mouseup', 'click'].forEach(t => el.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true, checked: el.classList.contains('is-checked')};
}'''

STATUS_JS = r'''() => {
    const items = [...document.querySelectorAll('.exercise-item')];
    const done = items.filter(it => it.querySelector('.is-checked')).length;
    const counter = [...document.querySelectorAll('*')]
        .map(e => (e.innerText || '').trim())
        .find(t => /^\d+\s*\/\s*\d+\s*题$/.test(t)) || null;
    const submitBtn = [...document.querySelectorAll('button,a,div,span')]
        .find(e => e.children.length === 0 && /^交卷$/.test((e.innerText || '').trim())) || null;
    return {total: items.length, answered: done, counter, hasSubmit: !!submitBtn};
}'''


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ensure_temp_dir()

    ap = argparse.ArgumentParser(description='期末考试作答')
    ap.add_argument('--port', type=int, default=9223)
    ap.add_argument('--answers', required=True, help='{"1":"B","20":"ABCD","23":"对"}')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--submit', action='store_true', help='答完立刻交卷')
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args()

    answers = {str(k): v for k, v in json.load(open(args.answers, encoding='utf-8')).items()}
    backend = PlaywrightBackend.attach(args.port, url_filter='examination.xuetangx.com')
    page = backend.page
    print(f'页面: {page.url}')

    items = backend.eval_js(READ_JS)
    if not items:
        print('✗ 读不到题目（不在试卷页？）')
        return 1
    print(f'共 {len(items)} 题')

    plan = []
    for it in items:
        key = str(it['n'])
        if key not in answers:
            continue
        ans = answers[key]
        is_judge = '判断' in it['type']
        if is_judge:
            idx = 0 if ans.strip() in {'对', '正确', '√', 'T', 'TRUE'} else 1
            kind, idxs, label = 'radio', [idx], ('对' if idx == 0 else '错')
        elif it['checks'] or '多选' in it['type']:
            idxs = [ord(c) - 65 for c in ans.upper() if 'A' <= c <= 'H']
            kind, label = 'check', ans
        else:
            idxs = [ord(c) - 65 for c in ans.upper() if 'A' <= c <= 'H']
            kind, label = 'radio', ans
        plan.append((it, kind, idxs, label))

    for it, kind, idxs, label in plan:
        texts = [o['text'] for o in (it['checks'] if kind == 'check' else it['radios'])]
        picked = [texts[i] if 0 <= i < len(texts) else '?' for i in idxs]
        print(f"  #{it['n']} [{it['type']}] 答 {label} → {' / '.join(picked) or '(空)'}")

    if args.dry_run:
        print('\n[dry-run] 没有点击')
        return 0

    if args.limit:
        plan = plan[:args.limit]

    # 一次只点一个，点完等一下：连续 dispatch 会被 Vue 合并掉，
    # 表现就是多选题最后只剩一个勾。
    for it, kind, idxs, label in plan:
        for idx in idxs:
            res = backend.eval_js(PICK_JS, it['n'], kind, idx)
            if not (isinstance(res, dict) and res.get('ok')):
                print(f"   x #{it['n']} 选项 {idx} 点击失败: {res}")
            page.wait_for_timeout(400)

    st = backend.eval_js(STATUS_JS)
    print(f"\n作答进度: {st.get('counter')}  已选 {st.get('answered')}/{st.get('total')}")

    # 回读校验
    after = backend.eval_js(READ_JS)
    bad = []
    for it, kind, idxs, label in plan:
        cur = next((x for x in after if x['n'] == it['n']), None)
        if not cur:
            continue
        opts = cur['checks'] if kind == 'check' else cur['radios']
        chosen = [i for i, o in enumerate(opts) if o['checked']]
        if sorted(chosen) != sorted(idxs):
            bad.append((it['n'], idxs, chosen))
    if bad:
        print(f'! 勾选状态不符 {bad[:5]}，重试一次')
        for n, want, got in bad:
            it = next((x for x in after if x['n'] == n), None)
            if not it:
                continue
            kind = 'check' if it['checks'] else 'radio'
            for idx in want:
                if idx in got:
                    continue
                backend.eval_js(PICK_JS, n, kind, idx)
                page.wait_for_timeout(450)
        after = backend.eval_js(READ_JS)
        bad = []
        for it, kind, idxs, label in plan:
            cur = next((x for x in after if x['n'] == it['n']), None)
            if not cur:
                continue
            opts = cur['checks'] if kind == 'check' else cur['radios']
            chosen = [i for i, o in enumerate(opts) if o['checked']]
            if sorted(chosen) != sorted(idxs):
                bad.append((it['n'], idxs, chosen))
        print('重试后: ' + ('✓ 全部一致' if not bad else f'仍有 {len(bad)} 处不符 {bad[:3]}'))
    else:
        print('✓ 全部勾选状态与答案一致')

    if not args.submit:
        print('未交卷（加 --submit 才会交）')
        return 0

    submit = backend.eval_js("""() => {
        const b = [...document.querySelectorAll('button,a,div,span')]
            .find(e => e.children.length === 0 && /^交卷$/.test((e.innerText || '').trim()));
        if (!b) return {ok: false, error: 'no submit'};
        b.scrollIntoView({block: 'center'});
        ['mousedown', 'mouseup', 'click'].forEach(t => b.dispatchEvent(new MouseEvent(t, {bubbles: true})));
        return {ok: true};
    }""")
    print('交卷点击:', submit)
    page.wait_for_timeout(2500)
    confirm = backend.eval_js("""() => {
        const b = [...document.querySelectorAll('.el-message-box__btns button, .el-dialog__footer button, button')]
            .find(x => /确定|确认|交卷/.test((x.innerText || '').trim()));
        if (!b) return {ok: false};
        ['mousedown', 'mouseup', 'click'].forEach(t => b.dispatchEvent(new MouseEvent(t, {bubbles: true})));
        return {ok: true, text: b.innerText.trim()};
    }""")
    print('确认:', confirm)
    page.wait_for_timeout(3000)
    print('现在 URL:', page.url)
    body = backend.eval_js("() => document.body.innerText.replace(/\\n{2,}/g,'\\n').slice(0,300)")
    print('--- 交卷后页面 ---')
    print(body)
    return 0


if __name__ == '__main__':
    sys.exit(main())
