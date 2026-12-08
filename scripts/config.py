#!/usr/bin/env python3
"""统一配置：端口、路径、课程地址、当前账号。

配置文件放在 .tmp/config.json（已 gitignore），不存在时用这里 DEFAULT 的值，
第一次保存才落盘。所有脚本都从这里取，避免课程 URL / 端口散落在各文件里。
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_DIR = os.path.join(ROOT, 'scripts')
DATA_DIR = os.path.join(ROOT, '.tmp')
CONFIG_PATH = os.path.join(DATA_DIR, 'config.json')

COURSE_SIGN = 'Wuhanty04021002450'
COURSE_CLASSROOM = '31377442'
COURSE_ID = '936971'
FIRST_VIDEO = '85304246'

DEFAULT = {
    'cdp_port': 9223,
    'webui_port': 8788,
    'course_url': (f'https://www.xuetangx.com/learn/space/{COURSE_SIGN}/{COURSE_SIGN}/'
                   f'{COURSE_CLASSROOM}/video/{FIRST_VIDEO}'),
    'accounts_dir': os.path.join(ROOT, '.profiles'),
    'account': 'default',
    # default 继续用之前那个已经登录好的 profile；新账号都在 .profiles/<名字>
    'profile_overrides': {
        'default': os.path.join(os.path.expanduser('~'), '.xuetangx-brush-profile'),
    },
    'extension_dir': os.path.join(ROOT, '.opencli-extension'),
    # 浏览器静音：刷课不需要声音，默认开
    'mute_audio': True,
}


USER_CONFIG_PATH = os.path.join(ROOT, 'config.json')


def _merge(cfg, path):
    if not os.path.exists(path):
        return cfg
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            stored = json.load(fh)
        if isinstance(stored, dict):
            cfg.update(stored)
    except (json.JSONDecodeError, OSError):
        pass
    return cfg


def load():
    # 两层：根目录 config.json（用户可编辑的基础配置）→ .tmp/config.json（运行时状态，如当前账号）
    cfg = _merge(dict(DEFAULT), USER_CONFIG_PATH)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                cfg.update(stored)
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CONFIG_PATH, 'w', encoding='utf-8') as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=1)


def get(key, default=None):
    return load().get(key, default)


def set_value(key, value):
    cfg = load()
    cfg[key] = value
    save(cfg)
    return cfg


def profile_dir(account=None):
    cfg = load()
    name = account or cfg.get('account') or 'default'
    return os.path.join(cfg['accounts_dir'], name)
