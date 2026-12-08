#!/usr/bin/env python3
"""homework.py 的离线自检：不需要登录、不需要真作业页。

用本机 Chrome（无头）加载三种模拟作业卡片的 DOM，验证：
  读题（judge / choice / fill 判定）、选项映射、点击事件序列、提交按钮定位。

跑法：.venv\\Scripts\\python.exe tests\\test_homework.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

import homework  # noqa: E402
from hw_backend import PlaywrightBackend, ensure_temp_dir  # noqa: E402

CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'

BASE_STYLE = '''
<style>
  .radio_xtb { padding: 6px; border: 1px solid #ccc; margin: 4px; cursor: pointer; }
  .submit-btn { margin-top: 8px; }
</style>
'''

# 注意：Page.set_content 只替换 document 内容，内联 <script> 不保证执行，
# 所以监听一律由测试在设置内容之后用 evaluate 注入。
INSTRUMENT = '''() => {
  window.__log = [];
  document.addEventListener('click', (e) => {
    const t = e.target;
    const label = ((t.innerText || t.tagName || '') + '').trim().slice(0, 24);
    window.__log.push('click:' + label);
  }, true);
  const ta = document.querySelector('textarea');
  if (ta) ta.addEventListener('input', () => window.__log.push('typed:' + ta.value));
}'''

JUDGE_HTML = f'''<!doctype html><meta charset="utf-8">{BASE_STYLE}
<div class="examquestion-title">地球是圆的。</div>
<div class="examquestion-main">
  <div class="radio_xtb panduan">对</div>
  <div class="radio_xtb panduan">错</div>
</div>
<button class="submit-btn">提交</button>'''

CHOICE_HTML = f'''<!doctype html><meta charset="utf-8">{BASE_STYLE}
<div class="examquestion-title">下列哪个是编程语言？</div>
<div class="examquestion-main">
  <div class="radio_xtb select">A. 番茄</div>
  <div class="radio_xtb select">B. 白菜</div>
  <div class="radio_xtb select">C. Python</div>
  <div class="radio_xtb select">D. 石头</div>
</div>
<div class="radios">
  <span class="btn">提交</span>
</div>'''

FILL_HTML = f'''<!doctype html><meta charset="utf-8">{BASE_STYLE}
<div class="examquestion-title">植物的光合作用主要发生在哪个细胞器？</div>
<div class="examquestion-main"><textarea placeholder="请输入答案"></textarea></div>
<button class="submit-btn">提交</button>'''

results = []


def check(name, cond, detail=''):
    results.append((name, bool(cond), detail))
    print(('  ✓ ' if cond else '  ✗ ') + name + (f'  [{detail}]' if detail and not cond else ''))


def main():
    from playwright.sync_api import sync_playwright

    ensure_temp_dir()
    pw = sync_playwright().start()
    browser = pw.chromium.launch(executable_path=CHROME, headless=True)
    page = browser.new_page()

    def fresh(html):
        page.set_content(html, wait_until='domcontentloaded')
        page.evaluate(INSTRUMENT)
        return PlaywrightBackend(page)

    def log():
        return page.evaluate('window.__log') or []

    print('\n[1] 判断题')
    be = fresh(JUDGE_HTML)
    info = homework.read_question(be)
    check('识别为 judge', info.get('type') == 'judge', repr(info))
    check('读出题面', info.get('question') == '地球是圆的。', info.get('question'))
    check('两个选项', len(info.get('options') or []) == 2, info.get('options'))
    check('signature 稳定', info['signature'] == homework.question_signature('地球是圆的。'))
    check('answer=对 → [0]', homework.pick_option_index(info, '对') == [0])
    check('answer=错 → [1]', homework.pick_option_index(info, '错') == [1])
    check('answer=√ → [0]', homework.pick_option_index(info, '√') == [0])

    ok, detail = homework.answer_question(be, info, '对')
    events = log()
    check('作答返回成功', ok, detail)
    check('选项收到点击（三连事件）', any('click:对' == e for e in events), str(events))
    check('提交按钮被点击', any('click:提交' == e for e in events), str(events))

    print('\n[2] 单选题（提交按钮是 span 不是 button）')
    be = fresh(CHOICE_HTML)
    info = homework.read_question(be)
    check('识别为 choice', info.get('type') == 'choice', repr(info.get('type')))
    check('四个选项', len(info.get('options') or []) == 4)
    check('answer=C → [2]', homework.pick_option_index(info, 'C') == [2])
    check('answer=c 小写也认', homework.pick_option_index(info, 'c') == [2])
    check('answer=3 序号也认', homework.pick_option_index(info, '3') == [2])
    check('answer=选项原文也认', homework.pick_option_index(info, 'Python') == [2])
    ok, detail = homework.answer_question(be, info, 'C')
    events = log()
    check('作答返回成功', ok, detail)
    check('点到 C', any(e.endswith('C. Python') for e in events), str(events))
    check('提交按钮被点击', any('click:提交' == e for e in events), str(events))

    print('\n[3] 填空题')
    be = fresh(FILL_HTML)
    info = homework.read_question(be)
    check('识别为 fill', info.get('type') == 'fill', repr(info.get('type')))
    ok, detail = homework.answer_question(be, info, '叶绿体')
    events = log()
    check('作答返回成功', ok, detail)
    check('textarea 收到文本', 'typed:叶绿体' in events, str(events))
    check('提交按钮被点击', any('click:提交' == e for e in events), str(events))

    print('\n[4] 没有作业页时的报错')
    be = fresh('<!doctype html><meta charset="utf-8"><p>nothing here</p>')
    info = homework.read_question(be)
    check('返回 ok=False', info.get('ok') is False, repr(info))
    check('给出原因', bool(info.get('error')))

    print('\n[5] 题库匹配')
    bank = {homework.normalize_key('地球是圆的。'): '对'}
    check('归一化后可命中', homework.lookup_answer(
        bank, {'question': '地球是 圆的。 ', 'signature': 'x'}) == '对')
    check('未命中返回 None', homework.lookup_answer(
        bank, {'question': '别的', 'signature': 'y'}) is None)

    browser.close()
    pw.stop()

    failed = [r for r in results if not r[1]]
    print(f'\n合计 {len(results)} 项，失败 {len(failed)} 项')
    for name, _, detail in failed:
        print(f'  - {name}: {detail}')
    return 0 if not failed else 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
