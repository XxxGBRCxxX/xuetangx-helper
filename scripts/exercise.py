#!/usr/bin/env python3
"""作业 / 考试自动作答（学堂在线 SPOC 的 /exercise/{id} 页面）。

页面结构（2026-12 实测）：
  .question .title            题型 + 分值，如「多选题 (2分)」
  .question .fuwenben         题干
  .answer .answerList span.radio_xtb   作答按钮：单选/判断 panduan，多选 multiply，内容是 A/B/C/D
  .btnCon button              提交按钮（未选答案时带 disable 类）

用法：
  python scripts/exercise.py --dry-run                 # 只读题
  python scripts/exercise.py --answer ACD               # 单选题直接给答案并提交
  python scripts/exercise.py --answers answers.json     # 题库（题面 → 答案）
  python scripts/exercise.py --url ".../exercise/85304295" --answer ACD

注意：作业提交机会有限（页面上会写「剩余 N 次」），脚本默认每次提交前打印题目与答案
并要求确认（--yes 可跳过确认）。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import BackendError, PlaywrightBackend, ensure_temp_dir  # noqa: E402

READ_JS = r'''() => {
    const q = document.querySelector('.question');
    if (!q) return {ok: false, error: 'no .question (not an exercise page?)'};
    const titleEl = q.querySelector('.title');
    const title = titleEl ? titleEl.innerText.trim() : '';
    const stem = q.querySelector('.fuwenben') ? q.querySelector('.fuwenben').innerText.trim() : '';
    const opts = [...document.querySelectorAll('.answer .answerList span.radio_xtb')]
        .map((el, i) => ({index: i, letter: (el.innerText || '').trim(), cls: el.className || ''}));
    const submitBtn = [...document.querySelectorAll('.btnCon button')]
        .find(b => /提交/.test(b.innerText || '')) || null;
    const times = document.querySelector('.btnCon .times');
    const done = /已完成/.test((document.querySelector('.progress-header-btn') || {}).innerText || '');
    return {
        ok: true,
        title,
        kind: /判断/.test(title) ? 'judge' : (/多选/.test(title) ? 'multi' : 'single'),
        stem,
        options: opts,
        submitDisabled: submitBtn ? /disable/.test(submitBtn.className) : null,
        chances: times ? times.innerText.trim() : null,
        pageText: (q.innerText || '').replace(/\n{2,}/g, '\n').slice(0, 600),
    };
}'''

CLICK_OPTION_JS = r'''([idx]) => {
    const els = [...document.querySelectorAll('.answer .answerList span.radio_xtb')];
    const el = els[idx];
    if (!el) return {ok: false, error: 'option not found: ' + idx};
    ['mousedown', 'mouseup', 'click'].forEach(t => el.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true, cls: el.className};
}'''

CLICK_SUBMIT_JS = r'''() => {
    const btn = [...document.querySelectorAll('.btnCon button')].find(b => /提交/.test(b.innerText || ''));
    if (!btn) return {ok: false, error: 'submit button not found'};
    if (/disable/.test(btn.className)) return {ok: false, error: 'submit disabled (nothing selected?)'};
    ['mousedown', 'mouseup', 'click'].forEach(t => btn.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true};
}'''

CONFIRM_DIALOG_JS = r'''() => {
    const btn = [...document.querySelectorAll('.el-message-box__btns button, .el-dialog__footer button')]
        .find(b => /确定|确认|提交/.test(b.innerText || ''));
    if (!btn) return {ok: false, error: 'no confirm dialog'};
    ['mousedown', 'mouseup', 'click'].forEach(t => btn.dispatchEvent(new MouseEvent(t, {bubbles: true})));
    return {ok: true, text: btn.innerText.trim()};
}'''


def letters_for(info, answer):
    """把答案（A/ABD/对/错）映射成选项序号。"""
    ans = (answer or '').strip()
    if info.get('kind') == 'judge':
        yes = ans.upper() in {'对', '正确', '√', 'T', 'TRUE', 'A', '1'}
        return [0] if yes else [1]
    picked = [c for c in ans.upper() if 'A' <= c <= 'H']
    return [ord(c) - ord('A') for c in picked]


def normalize_stem(text):
    return ''.join((text or '').split()).lower()


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ensure_temp_dir()

    ap = argparse.ArgumentParser(description='作业/考试自动作答')
    ap.add_argument('--port', type=int, default=9223)
    ap.add_argument('--url', default=None, help='作业页地址；不给就用当前页')
    ap.add_argument('--answer', default=None, help='本次答案，如 ACD / 对 / 错')
    ap.add_argument('--answers', default=None, help='题库 JSON（题面前缀 → 答案）')
    ap.add_argument('--dry-run', action='store_true', help='只读题不点')
    ap.add_argument('--yes', action='store_true', help='跳过提交前确认')
    args = ap.parse_args()

    backend = PlaywrightBackend.attach(args.port)
    page = backend.page
    if args.url:
        page.goto(args.url, wait_until='domcontentloaded', timeout=60000)
        page.wait_for_timeout(4000)
    print(f'页面: {page.url}')

    info = backend.eval_js(READ_JS)
    if not isinstance(info, dict) or not info.get('ok'):
        print(f'✗ 读不到题目：{(info or {}).get("error") if isinstance(info, dict) else info}')
        print('  先把 Chrome 停在作业页（左侧点「作业 xxx」进来）再跑')
        return 1

    print(f"题型: {info['title']}   提交机会: {info.get('chances') or '未知'}")
    print('-' * 50)
    print(info['pageText'])
    print('-' * 50)

    answer = args.answer
    if not answer and args.answers and os.path.exists(args.answers):
        bank = json.load(open(args.answers, encoding='utf-8'))
        key = normalize_stem(info['stem'])
        for q, a in bank.items():
            if normalize_stem(q) and normalize_stem(q) in key:
                answer = a
                print(f'题库命中: {q[:30]} → {a}')
                break
    if not answer:
        print('✗ 没给答案（--answer 或 --answers），只读到题')
        return 1

    picked = letters_for(info, answer)
    if not picked:
        print(f'✗ 答案无法映射到选项: {answer!r}')
        return 1
    letters = ''.join(chr(65 + i) for i in picked)
    print(f'答案: {answer} → 选项 {letters}')

    if args.dry_run:
        print('[dry-run] 没有点击')
        return 0

    if not args.yes:
        try:
            if input('确认提交？(y/N) ').strip().lower() not in ('y', 'yes'):
                print('已取消')
                return 0
        except EOFError:
            print('没有交互输入，加 --yes 才会提交')
            return 1

    for idx in picked:
        res = backend.eval_js(CLICK_OPTION_JS, idx)
        if not (isinstance(res, dict) and res.get('ok')):
            print(f'✗ 点选项 {idx} 失败: {res}')
            return 1
        page.wait_for_timeout(350)

    res = backend.eval_js(CLICK_SUBMIT_JS)
    print(f'提交: {res}')
    page.wait_for_timeout(1200)
    confirm = backend.eval_js(CONFIRM_DIALOG_JS)
    if isinstance(confirm, dict) and confirm.get('ok'):
        print(f'确认弹窗: 点了「{confirm.get("text")}」')
        page.wait_for_timeout(2000)

    after = backend.eval_js(READ_JS)
    if isinstance(after, dict) and after.get('ok'):
        print('--- 提交后 ---')
        print(after['pageText'][:300])
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except BackendError as exc:
        print(f'✗ {exc}')
        sys.exit(2)
