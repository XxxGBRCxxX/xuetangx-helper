#!/usr/bin/env python3
"""作业自动答题 —— 判断题 / 单选题 / 多选题 / 填空题。

两种后端（见 hw_backend.py）：

* ``--backend playwright``（默认）：playwright 通过 CDP 接管已登录的 Chrome，
  不需要任何扩展；和本项目刷视频/图文/讨论走同一条路。
* ``--backend opencli``：走 opencli 的 ``browser`` 原语，需要在同一个 Chrome 里装
  Browser Bridge 扩展（chrome://extensions → 开发者模式 → 加载已解压扩展）。

答案从哪来：

* ``--mode interactive``（默认）：读题 → 终端里问你 → 按你的答案点。
* ``--mode json``：查题库（``--answers answers.json``，题面 → 答案），没命中就跳过。
* ``--mode auto``：判断题按"对"、选择题按 A —— 只是给联调用，正式答题别用。

用法：

  python scripts/homework.py                      # 接管 9223 的 Chrome，逐题问
  python scripts/homework.py --dry-run            # 只读题打印，不点任何东西
  python scripts/homework.py --mode json --answers answers.json
  python scripts/homework.py --backend opencli --session hw
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hw_backend import BackendError, OpenCliBackend, PlaywrightBackend  # noqa: E402

# 题目区块：学银/学堂在线的作业页用 .examquestion-title / .examquestion-main
READ_JS = r'''() => {
    const titleEl = document.querySelector('.examquestion-title')
        || document.querySelector('.examquestion-main');
    if (!titleEl) return {ok: false, error: 'no question on page'};

    const question = (titleEl.innerText || '').trim();
    const radios = [...document.querySelectorAll('.radio_xtb')];
    const display = radios.filter(el => el.offsetParent !== null || radios.length <= 8);
    const options = radios.map((el, i) => ({
        index: i,
        text: (el.innerText || '').trim(),
        cls: el.className || ''
    }));

    const firstCls = radios.length ? (radios[0].className || '') : '';
    const checkboxes = [...document.querySelectorAll('input[type=checkbox]')].length;
    let type = 'fill';
    if (/panduan/i.test(firstCls)) type = 'judge';
    else if (radios.length) type = 'choice';
    else if (checkboxes) type = 'choice';

    const textarea = document.querySelector('textarea');
    if (type === 'fill' && !textarea) {
        // 有的填空是 input[type=text]
        if (!document.querySelector('input[type=text], input:not([type])')) {
            return {ok: false, error: 'unsupported question layout'};
        }
    }

    return {
        ok: true,
        question,
        type,
        options,
        visibleOptions: display.length,
        hasTextarea: !!textarea,
        className: firstCls,
        done: /已完成|已提交|查看解析/.test(document.body.innerText.slice(0, 4000))
    };
}'''

FIND_SUBMIT_JS = r'''() => {
    let btn = document.querySelector('.submit-btn');
    if (!btn) {
        const cands = [...document.querySelectorAll('button, .btn, a, span, div')];
        btn = cands.find(el => {
            const t = (el.innerText || '').trim();
            if (!t || t.length > 6) return false;
            if (!/^(提交|提交答案|确定|保存|保存并提交)$/.test(t)) return false;
            return el.offsetParent !== null;
        }) || null;
    }
    if (!btn) return {ok: false, error: 'submit button not found'};
    document.querySelectorAll('[data-hw-submit]').forEach(e => e.removeAttribute('data-hw-submit'));
    btn.setAttribute('data-hw-submit', '1');
    return {ok: true, text: (btn.innerText || '').trim()};
}'''

SUBMIT_SELECTOR = '[data-hw-submit="1"]'

AFFIRMATIVE = {'对', '正确', '√', 'T', 'TRUE', 'YES', 'Y', '1'}
NEGATIVE = {'错', '错误', '×', 'X', 'F', 'FALSE', 'NO', 'N', '0'}
FILL_SELECTOR = 'textarea, input[type=text], input:not([type])'


def normalize_key(text):
    """题面归一化：去空白、全角转半角常见符号，用于题库匹配。"""
    if not text:
        return ''
    s = re.sub(r'\s+', '', text)
    s = s.replace('（', '(').replace('）', ')').replace('，', ',')
    return s.lower()


def question_signature(text):
    return hashlib.sha1(normalize_key(text).encode('utf-8')).hexdigest()[:12]


def read_question(backend):
    """读当前题面与选项。返回 dict；页面上没有题目时返回 {'ok': False}。"""
    data = backend.eval_js(READ_JS)
    if not isinstance(data, dict):
        return {'ok': False, 'error': f'unexpected payload: {data!r}'}
    if data.get('ok'):
        data['signature'] = question_signature(data.get('question', ''))
    return data


def strip_option_label(text):
    """去掉选项前缀：'A.' / 'B、' / 'C)' / 'D：' 这类。"""
    return re.sub(r'^[A-Za-z]\s*[.、,):：\-]\s*', '', (text or '')).strip()


def pick_option_index(question_info, answer):
    """把答案（对/错、A/B/C、选项原文）映射成选项序号列表；认不出返回 None。"""
    qtype = question_info.get('type')
    options = question_info.get('options') or []
    ans = (answer or '').strip()

    if qtype == 'judge':
        target = AFFIRMATIVE if ans.upper() in AFFIRMATIVE else NEGATIVE
        for opt in options:
            if opt['text'].strip().upper() in target:
                return [opt['index']]
        # 选项文字认不出：按位置兜底（0=对，1=错）
        if ans.upper() in AFFIRMATIVE:
            return [0]
        return [1] if len(options) > 1 else None

    if qtype == 'choice':
        letters = re.findall(r'[A-Ha-h]', ans)
        compact = ''.join(ch.upper() for ch in ans if ch.isalpha())
        if compact and all(ch in 'ABCDEFGH' for ch in compact) and len(compact) <= len(options):
            return [ord(ch) - ord('A') for ch in compact]
        if ans.isdigit():
            idx = int(ans) - 1
            return [idx] if 0 <= idx < len(options) else None
        norm = normalize_key(ans)
        for opt in options:
            if normalize_key(strip_option_label(opt['text'])) == norm:
                return [opt['index']]
        return None

    return None


def answer_question(backend, question_info, answer):
    """作答并提交。返回 (ok, detail)。"""
    qtype = question_info.get('type')

    if qtype in ('judge', 'choice'):
        picked = pick_option_index(question_info, answer)
        if picked is None:
            return False, f'答案无法映射到选项: {answer!r}'
        for idx in picked:
            res = backend.click('.radio_xtb', idx)
            if not isinstance(res, dict) or not res.get('ok'):
                return False, f'点击选项 {idx} 失败: {res}'
            backend.wait(300)
        detail = f'选择 {sorted(set(picked))}'
    elif qtype == 'fill':
        res = backend.fill(FILL_SELECTOR, answer)
        if not isinstance(res, dict) or not res.get('ok'):
            return False, f'填答案失败: {res}'
        detail = f'填入 {answer!r}'
    else:
        return False, f'不支持的题型: {qtype}'

    submit = backend.eval_js(FIND_SUBMIT_JS)
    if not isinstance(submit, dict) or not submit.get('ok'):
        return False, f'没找到提交按钮: {submit}'
    backend.click(SUBMIT_SELECTOR, 0)
    backend.wait(800)
    return True, f'{detail} → 点了「{submit.get("text")}」'


def load_answers(path):
    if not path:
        return {}
    if not os.path.exists(path):
        return {}
    with open(path, 'r', encoding='utf-8') as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise SystemExit(f'题库格式不对，应为 {{"题面": "答案"}}: {path}')
    return {normalize_key(k): v for k, v in raw.items()}


def lookup_answer(bank, question_info):
    key = normalize_key(question_info.get('question', ''))
    if key in bank:
        return bank[key]
    sig = question_info.get('signature')
    if sig and sig in bank:
        return bank[sig]
    return None


def save_answer(path, question_info, answer):
    """把这次答案追加进题库，下次同题直接命中。"""
    if not path:
        return
    data = {}
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError):
            data = {}
    data[question_info.get('question', '')] = answer
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def ask_interactive(question_info):
    options = question_info.get('options') or []
    print('\n' + '=' * 60)
    print(f"[{question_info.get('type')}] {question_info.get('question')}")
    for opt in options:
        print(f"  {opt['index']}: {opt['text']}")
    hint = '对/错' if question_info.get('type') == 'judge' else (
        'A/B/C...' if question_info.get('type') == 'choice' else '答案文本')
    try:
        ans = input(f'答案（{hint}，回车跳过）: ').strip()
    except EOFError:
        return None
    return ans or None


def auto_answer(question_info):
    qtype = question_info.get('type')
    if qtype == 'judge':
        return '对'
    if qtype == 'choice':
        return 'A'
    return '略'


def build_backend(args):
    if args.backend == 'opencli':
        backend = OpenCliBackend(session=args.session)
        # opencli 是 lease 模型：先把 Chrome 当前活动标签绑到该 session。
        # bind 在某些窗口组合下会报 bound_tab_not_found（比如 automation 窗口
        # 被最小化、或者目标标签在别的窗口里），这时只要 session 已经指着
        # 一个真页面（不是 about:blank）就继续用，不打断流程。
        try:
            backend.bind()
        except BackendError as exc:
            current = ''
            try:
                current = backend.url or ''
            except BackendError:
                pass
            if not current or current == 'about:blank':
                raise BackendError(
                    f'{exc}；请先在 Chrome 里点一下目标作业标签页，再重跑一次'
                ) from exc
            print(f'! bind 没成功（{exc}），沿用 session {args.session} 已绑定的页面：{current}')
        return backend
    port = args.cdp_port or None
    if port is None:
        from auto_chrome import scan_cdp_ports
        port = scan_cdp_ports()
    if not port:
        raise BackendError('没找到 CDP 端口：先跑 start_chrome.bat 打开带 9223 的 Chrome')
    return PlaywrightBackend.attach(port)


def run(args):
    bank = load_answers(args.answers)
    backend = build_backend(args)
    print(f'✓ 后端 {backend.name}，页面 {backend.url}')
    print(f'✓ 题库 {args.answers or "(未启用)"}：{len(bank)} 条；模式 {args.mode}')

    if args.start_url:
        backend.goto(args.start_url)
        backend.wait(1500)

    answered = 0
    skipped = 0
    seen = set()

    for step in range(1, args.max_questions + 1):
        info = read_question(backend)
        if not info.get('ok'):
            print(f'\n[第 {step} 题] 读不到题目：{info.get("error")} —— 停在作业页再跑一次')
            break

        sig = info['signature']
        print(f"\n[第 {step} 题] {info['question'][:80]}")
        if sig in seen:
            print('  同一题重复出现，可能已经提交完或没有下一题了，停止。')
            break
        seen.add(sig)

        answer = None
        if args.mode == 'json':
            answer = lookup_answer(bank, info)
            if answer is None:
                print('  题库里没有这道题，跳过（用 --mode interactive 现答并写回题库）')
                skipped += 1
                if not args.keep_going:
                    break
                continue
        elif args.mode == 'auto':
            answer = auto_answer(info)
            print(f'  auto 兜底答案: {answer}')
        else:
            answer = lookup_answer(bank, info) or ask_interactive(info)
            if answer is None:
                print('  跳过')
                skipped += 1
                break

        if args.dry_run:
            print(f'  [dry-run] 会作答：{answer}')
            answered += 1
            if args.once:
                break
            continue

        ok, detail = answer_question(backend, info, answer)
        print(('  ✓ ' if ok else '  ✗ ') + detail)
        if ok:
            answered += 1
            save_answer(args.answers, info, answer)
        backend.wait(args.interval)

        if args.once or ok is False:
            break

    print(f'\n完成：作答 {answered} 题，跳过 {skipped} 题')
    return 0 if answered or skipped or args.dry_run else 1


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description='学银/学堂在线作业自动答题')
    parser.add_argument('--backend', choices=['playwright', 'opencli'], default='playwright')
    parser.add_argument('--session', default='hw', help='opencli 后端用的 session 名')
    parser.add_argument('--cdp-port', type=int, default=None, help='CDP 端口（默认自动扫描）')
    parser.add_argument('--start-url', default=None, help='先去这个地址（可选）')
    parser.add_argument('--mode', choices=['interactive', 'json', 'auto'], default='interactive')
    parser.add_argument('--answers', default='answers.json', help='题库路径（同时作为写回目标）')
    parser.add_argument('--max-questions', type=int, default=50)
    parser.add_argument('--interval', type=int, default=1000, help='每题之间等多少毫秒')
    parser.add_argument('--keep-going', action='store_true', help='题库没命中时继续往后翻')
    parser.add_argument('--once', action='store_true', help='只处理一题')
    parser.add_argument('--dry-run', action='store_true', help='只读题和查答案，不点任何东西')
    args = parser.parse_args(argv)

    try:
        return run(args)
    except BackendError as exc:
        print(f'✗ {exc}')
        return 2
    except KeyboardInterrupt:
        print('\n已中断')
        return 130


if __name__ == '__main__':
    sys.exit(main())
