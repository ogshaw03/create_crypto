# -*- coding: utf-8 -*-
"""シーンのファイルと書き出し先のフォルダ（Maya なしで動く）。

書き出し先の形:
    <書き出し先>/<シーン名>/<レイヤー名>/<レイヤー名>.0001.png
    <書き出し先>/<シーン名>/<カメラ名>/<レイヤー名>/<レイヤー名>.0001.png   （カメラが 2 つ以上のとき）
"""
from __future__ import annotations

import os
import re
import shutil

SCENE_EXT = (".ma", ".mb")
PADDING = 4


def _natural(name):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", name)]


def find_scenes(folder):
    """フォルダの中のシーン（.ma / .mb）のフルパス。名前の順（shot2 は shot10 より前）。サブフォルダは見ない。"""
    if not folder or not os.path.isdir(folder):
        return []
    names = [n for n in os.listdir(folder)
             if os.path.splitext(n)[1].lower() in SCENE_EXT and os.path.isfile(os.path.join(folder, n))]
    return [os.path.join(folder, n).replace("\\", "/") for n in sorted(names, key=_natural)]


def folder_names(scenes):
    """{シーンのパス: 書き出し先のフォルダの名前}。シーン名（拡張子なし）。
    同じ名前の .ma と .mb があるときは、後のほうに拡張子を付ける（shot010_mb）。"""
    out, used = {}, set()
    for path in scenes:
        stem, ext = os.path.splitext(os.path.basename(path))
        name = stem if stem.lower() not in used else stem + "_" + ext[1:].lower()
        base, n = name, 1
        while name.lower() in used:
            n += 1
            name = "%s_%d" % (base, n)
        used.add(name.lower())
        out[path] = name
    return out


def has_output(folder):
    """書き出した素材（png）がもうあるか。"""
    return any(f.lower().endswith(".png") for _d, _s, files in os.walk(folder) for f in files)


def frame_list(start, end, step=1):
    """書き出すフレーム（整数）。"""
    start, end, step = int(round(start)), int(round(end)), max(1, int(round(step)))
    return list(range(start, end + 1, step))


def safe_folder(name):
    """フォルダの名前に使えない文字を '_' にする（ネームスペースの ':' など）。"""
    return re.sub(r'[\\/:*?"<>|]', "_", name)


def _sequence(folder, name):
    """folder の中の <name>.<番号>.png（番号の順）。"""
    pat = re.compile(r"^%s\.(-?\d+)\.png$" % re.escape(name), re.IGNORECASE)
    found = [(int(m.group(1)), m.group(0)) for m in map(pat.match, os.listdir(folder)) if m] if os.path.isdir(folder) else []
    return [f for _n, f in sorted(found)]


def frame_file(name, frame):
    return "%s.%s%0*d.png" % (name, "-" if frame < 0 else "", PADDING, abs(frame))


def part_folder(folder):
    """書き出している途中のフォルダ（空にして返す）。全部書けてから commit で本当のフォルダに移す。"""
    part = folder + ".part"
    if os.path.isdir(part):
        shutil.rmtree(part)
    os.makedirs(part)
    return part


def discard(part):
    shutil.rmtree(part, ignore_errors=True)


def commit(part, folder, name, frame_numbers):
    """part の連番を folder に移す。番号は frame_numbers（フレームの一覧を渡したプレイブラストは、番号を 0 から付ける）。
    前に書き出した同じ名前の連番は消す（フレーム範囲が短くなったときに古い絵が残らない）。"""
    new = _sequence(part, name)
    os.makedirs(folder, exist_ok=True)
    for f in _sequence(folder, name):
        os.remove(os.path.join(folder, f))
    for f, n in zip(new, frame_numbers):
        shutil.move(os.path.join(part, f), os.path.join(folder, frame_file(name, n)))
    shutil.rmtree(part, ignore_errors=True)


def count_frames(folder, name):
    return len(_sequence(folder, name))
