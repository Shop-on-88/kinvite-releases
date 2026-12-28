import hashlib
import json
import os
import shutil
import time
import urllib.request

from engine import app_dir

VERSION = "1.3.0"
BASE = os.environ.get(
    "KINVITE_UPDATE_BASE",
    "https://raw.githubusercontent.com/Shop-on-88/kinvite-releases/main/",
)


def _get(name, timeout=25):
    url = BASE + name
    url += ("&" if "?" in url else "?") + "t=%d" % int(time.time())
    req = urllib.request.Request(url, headers={"User-Agent": "KINVITE-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def vtuple(v):
    return tuple(int(x) for x in str(v).strip().split("."))


def check():
    """새 버전이 있으면 version.json 내용(dict), 없으면 None"""
    info = json.loads(_get("version.json").decode("utf-8"))
    return info if vtuple(info["version"]) > vtuple(VERSION) else None


def apply(info):
    """version.json 에 적힌 파일을 받아 검증한 뒤 교체한다. data 폴더는 건드리지 않는다."""
    d = app_dir()
    staged = {}
    for name, sha in info["files"].items():
        if "/" in name or "\\" in name or not name.endswith(".py"):
            raise ValueError("허용되지 않는 파일: " + name)
        data = _get(name)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(name + " 파일 검증 실패 (잠시 후 다시 시도하세요)")
        compile(data, name, "exec")
        staged[name] = data
    bdir = os.path.join(d, "backup")
    os.makedirs(bdir, exist_ok=True)
    for name, data in staged.items():
        p = os.path.join(d, name)
        if os.path.exists(p):
            shutil.copy2(p, os.path.join(bdir, name))
        tmp = p + ".new"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
    return list(staged)
