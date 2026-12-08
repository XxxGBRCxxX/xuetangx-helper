#!/usr/bin/env python3
"""把项目打成「解压即可跑」的 zip。

打包内容：源码 + bat + 说明 + 示例答案表 + OpenCLI 扩展（可选）。
排除：.venv / .tmp / .profiles / _legacy_bat / __pycache__ / .git / dist。
别人解压后：双击 install.bat（一次性装依赖）→ 双击 一键启动.bat。

用法：python tools/make_package.py
输出：dist/xuetangx-complete-<日期>.zip
"""
import datetime
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAMP = datetime.datetime.now().strftime('%Y%m%d')
OUT_DIR = os.path.join(ROOT, 'dist')
OUT = os.path.join(OUT_DIR, f'xuetangx-complete-{STAMP}.zip')

INCLUDE_FILES = [
    'README.md',
    'SKILL.md',
    'requirements.txt',
    'config.json',
    '一键启动.bat',
    'xuetangx.bat',
    'install.bat',
    '.gitignore',
]
INCLUDE_DIRS = [
    'scripts',
    'tests',
    '.opencli-extension',
    '_legacy_bat',
]
SKIP_DIRS = {'__pycache__', '.git', '.venv', '.tmp', '.profiles', 'dist', 'node_modules'}
SKIP_EXT = {'.pyc', '.pyo', '.log', '.crx', '.pem'}


def add_dir(zf, path, arc_root):
    for cur, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if os.path.splitext(name)[1].lower() in SKIP_EXT:
                continue
            full = os.path.join(cur, name)
            arc = os.path.join(arc_root, os.path.relpath(full, path)).replace('\\', '/')
            zf.write(full, arc)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    count = 0
    with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in INCLUDE_FILES:
            path = os.path.join(ROOT, name)
            if os.path.exists(path):
                zf.write(path, name)
                count += 1
                # 中文文件名在部分解压工具里会乱码，额外放一份 ASCII 名的同样内容
                if name == '一键启动.bat':
                    zf.write(path, 'start.bat')
        for name in INCLUDE_DIRS:
            path = os.path.join(ROOT, name)
            if os.path.isdir(path):
                add_dir(zf, path, name)
                count += 1

        # 示例答案表：只在存在时带上，方便别人照着改
        tmp = os.path.join(ROOT, '.tmp')
        for name in ('ex_answers.json', 'exam_answers.json', 'exercises.json'):
            src = os.path.join(tmp, name)
            if os.path.exists(src):
                zf.write(src, f'examples/{name}')
                count += 1

        readme = (
            '解压后两步：\n'
            '  1) 双击 install.bat   （首次装 python 依赖，需要联网，约 2 分钟）\n'
            '  2) 双击 start.bat     （= 一键启动.bat；起 Chrome + 面板）\n'
            '\n'
            '改课程：编辑 config.json 里的 course_url（换成你的课程任意课时地址）。\n'
            '换账号：python scripts\\accounts.py add 名字 / use 名字，再跑 一键启动.bat。\n'
            '面板：http://127.0.0.1:8788\n'
            '\n'
            'examples/ 下是答案表样例：\n'
            '  ex_answers.json   作业（"第3讲作业": "ACD"）→ 放到 .tmp/ex_answers.json\n'
            '  exam_answers.json 考试（"1": "B", "20": "ABCD", "23": "对"）→ .tmp/exam_answers.json\n'
            '  exercises.json    抓到的题目（collect_exercises.py 的输出）\n'
        )
        zf.writestr('解压后先看我.txt', readme.encode('utf-8'))

    size = os.path.getsize(OUT)
    with zipfile.ZipFile(OUT) as zf:
        entries = len(zf.namelist())
    print(f'✓ {OUT}')
    print(f'  {entries} 个文件, {size/1024:.0f} KB, {count} 个来源')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
