# -*- coding: utf-8 -*-
"""シーンを開いて、クリプトのレンダーレイヤーをプレイブラストする処理。

- クリプトのレイヤーを作る処理は create_crypto.core.ensure_characters を呼ぶだけ（ここには作らない）。
- シーンは開くだけで、保存しない。
- 素材として使えるように、色は create_crypto の色（#rrggbb）がそのまま画像に入るようにする：
  カラーマネジメント・アンチエイリアス・影などを切り、背景は黒（アルファ 0）。
- 画角と範囲はレンダリングと同じ：レンダー設定の解像度・カメラ。カメラのオーバースキャンとゲートは切る。
"""
from __future__ import annotations

import fnmatch
import os

import maya.cmds as cmds

from create_crypto import core as crypto

from . import files

WINDOW = "cryptoPlayblastView"
FRAMES_RENDER, FRAMES_TIMELINE = "render", "timeline"


class PlayblastError(RuntimeError):
    """利用者に見せるエラー（日本語）。"""


class Options(object):
    """書き出しの設定。"""

    def __init__(self, output, keep_existing=True, frames=FRAMES_RENDER, camera="", antialias=False, dg=False):
        self.output = output
        self.keep_existing = keep_existing     # もうあるクリプトのレイヤーは作り直さない
        self.frames = frames
        self.camera = camera.strip()           # カメラの名前（* が使える）。空ならレンダー設定のカメラ
        self.antialias = antialias
        self.dg = dg                           # 書き出し中だけ評価モードを DG に


def check_create_crypto():
    if not hasattr(crypto, "ensure_characters"):
        raise PlayblastError("CREATE_CRYPTO の版が古いので使えません。\n"
                             "install_create_crypto.py をビューポートにドロップして、両方を入れ直してください。")


# ---------------------------------------------------------------------------
# シーン
# ---------------------------------------------------------------------------
def _same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def open_scene(path):
    """シーンを開く（確認のダイアログは出さない）。開けたが読み込みのエラーがあったときは、その 1 行目を返す。"""
    try:
        cmds.file(path, open=True, force=True, prompt=False, ignoreVersion=True)
    except RuntimeError as exc:
        if not _same_path(cmds.file(query=True, sceneName=True) or ".", path):
            raise PlayblastError("シーンを開けませんでした: %s" % str(exc).strip().splitlines()[0])
        return str(exc).strip().splitlines()[0]          # リファレンスの中の小さなエラーなど（シーンは開いている）
    return ""


def _transform(shape):
    return cmds.listRelatives(shape, parent=True, fullPath=True)[0]


def _short(node):
    return node.rsplit("|", 1)[-1]


def cameras(pattern=""):
    """書き出すカメラ（シェイプ）の一覧。

    pattern があれば、その名前のカメラ（ネームスペースは付けても付けなくてもよい。* が使える）。
    なければレンダー設定のカメラ。最初からある persp・top などは、ほかにカメラがないときだけ使う。"""
    shapes = cmds.ls(type="camera", long=True) or []
    if pattern:
        found = [c for c in shapes if any(
            fnmatch.fnmatchcase(n, pattern) for n in (_short(_transform(c)), _short(_transform(c)).rsplit(":", 1)[-1]))]
        if not found:
            raise PlayblastError("カメラ「%s」がありません" % pattern)
        return found
    default = [c for c in shapes if cmds.camera(c, query=True, startupCamera=True)]
    own = [c for c in shapes if c not in default]
    renderable = [c for c in shapes if cmds.getAttr(c + ".renderable")]
    chosen = [c for c in renderable if c in own]
    if chosen:
        return chosen
    shot = [c for c in own if not cmds.getAttr(c + ".orthographic")]
    if len(shot) == 1:                              # レンダー設定は persp のままだが、ショットのカメラが 1 つだけある
        return shot
    if len(shot) > 1:
        raise PlayblastError("どのカメラで書き出すか決められません（%s）。レンダー設定でカメラを選ぶか、"
                             "「カメラ」に名前を入れてください" % "、".join(_short(_transform(c)) for c in shot[:5]))
    if renderable:
        return renderable
    raise PlayblastError("レンダー設定にカメラがありません")


def frames(mode):
    """(フレームの一覧, 注意の文)。"""
    if mode == FRAMES_RENDER and cmds.getAttr("defaultRenderGlobals.animation"):
        g = "defaultRenderGlobals."
        return files.frame_list(cmds.getAttr(g + "startFrame"), cmds.getAttr(g + "endFrame"),
                                cmds.getAttr(g + "byFrameStep")), ""
    out = files.frame_list(cmds.playbackOptions(query=True, minTime=True), cmds.playbackOptions(query=True, maxTime=True))
    return out, ("レンダー設定が 1 フレームだけなので、タイムスライダーの範囲を使いました" if mode == FRAMES_RENDER else "")


def _force_set(plug, value):
    """値を入れる（ロックは外す）。入らなければ False。シーンは保存しないので戻さない。"""
    try:
        if not cmds.objExists(plug):
            return True
        if cmds.getAttr(plug) == value:
            return True
        if cmds.getAttr(plug, lock=True):
            cmds.setAttr(plug, lock=False)
        cmds.setAttr(plug, value)
        return True
    except RuntimeError:
        return False


def prepare_scene(antialias):
    """開いたシーンを、色がそのまま出る・レンダリングと同じものだけが写る状態にする。注意の一覧を返す。"""
    notes = []
    hw = "hardwareRenderingGlobals."
    ok = _force_set("defaultColorMgtGlobals.cmEnabled", False)
    ok &= _force_set(hw + "multiSampleEnable", bool(antialias))
    for a in ("ssaoEnable", "motionBlurEnable", "hwFogEnable", "lineAAEnable"):
        ok &= _force_set(hw + a, False)
    if not ok:
        notes.append("表示の設定を変えられないので、色がずれているかもしれません")
    hidden = 0                                       # レンダリングに写らないもの（Primary Visibility がオフ）は隠す
    for s in cmds.ls(type=list(crypto.SHAPE_TYPES), long=True, noIntermediate=True) or []:
        if not cmds.getAttr(s + ".primaryVisibility"):
            hidden += not _force_set(s + ".visibility", False)
    if hidden:
        notes.append("レンダリングに写らないオブジェクト %d 個を隠せませんでした" % hidden)
    return notes


def prepare_camera(shape):
    """オーバースキャン・ゲート・パン/ズーム（画角がずれる）と被写界深度（色が混ざる）を切る。"""
    ok = _force_set(shape + ".overscan", 1.0)
    ok &= _force_set(shape + ".panZoomEnabled", False)
    for a in ("depthOfField", "displayResolution", "displayFilmGate", "displayGateMask", "displaySafeAction", "displaySafeTitle",
              "displayFieldChart", "displayFilmPivot", "displayFilmOrigin"):
        _force_set("%s.%s" % (shape, a), False)
    return [] if ok else ["カメラのオーバースキャンを切れないので、画角がずれているかもしれません"]


# ---------------------------------------------------------------------------
# ビューポート
# ---------------------------------------------------------------------------
class View(object):
    """書き出し専用の小さなウィンドウ（利用者のビューポートの設定は触らない）。
    表示していないパネルでは何も写らないので、ウィンドウは出しておく。背景の色と評価モードは終わったら戻す。"""

    def __init__(self, dg=False):
        self.dg = dg

    def __enter__(self):
        self.gradient = cmds.displayPref(query=True, displayGradient=True)
        self.background = cmds.displayRGBColor("background", query=True)
        self.evaluation = cmds.evaluationManager(query=True, mode=True)[0]
        self.panel = None
        cmds.displayPref(displayGradient=False)
        cmds.displayRGBColor("background", 0, 0, 0)
        return self

    def __exit__(self, *_exc):
        if cmds.window(WINDOW, exists=True):
            cmds.deleteUI(WINDOW)
        cmds.displayPref(displayGradient=self.gradient)
        cmds.displayRGBColor("background", *self.background)
        if cmds.evaluationManager(query=True, mode=True)[0] != self.evaluation:
            cmds.evaluationManager(mode=self.evaluation)
        return False

    def _ensure(self):
        if self.panel and cmds.window(WINDOW, exists=True) and cmds.modelPanel(self.panel, exists=True):
            return
        if cmds.window(WINDOW, exists=True):
            cmds.deleteUI(WINDOW)
        cmds.window(WINDOW, title="クリプトの書き出し中（閉じないでください）", widthHeight=(480, 290))
        cmds.paneLayout()
        self.panel = cmds.modelPanel(menuBarVisible=False)
        cmds.showWindow(WINDOW)

    def setup(self, camera):
        self._ensure()
        p = self.panel
        cmds.modelEditor(p, edit=True, rendererName="vp2Renderer")
        cmds.modelEditor(p, edit=True, camera=_transform(camera))
        cmds.modelEditor(p, edit=True, allObjects=False)
        cmds.modelEditor(p, edit=True, polymeshes=True, nurbsSurfaces=True, subdivSurfaces=True, grid=False,
                         headsUpDisplay=False, manipulators=False, displayAppearance="smoothShaded",
                         wireframeOnShaded=False, displayTextures=True, displayLights="default", shadows=False,   # テクスチャ：顔のマスクなど
                         useDefaultMaterial=False, xray=False, jointXray=False, backfaceCulling=False,
                         fogging=False, selectionHiliteDisplay=False)
        if self.dg and cmds.evaluationManager(query=True, mode=True)[0] != "off":
            cmds.evaluationManager(mode="off")

    def playblast(self, path, frame_numbers, size):
        """path（拡張子なし）に連番 PNG。"""
        cmds.select(clear=True)
        cmds.playblast(editorPanelName=self.panel, frame=frame_numbers, format="image", compression="png", filename=path,
                       framePadding=files.PADDING, widthHeight=size, percent=100, viewer=False, showOrnaments=False,
                       offScreen=True, forceOverwrite=True, clearCache=True)


# ---------------------------------------------------------------------------
# 書き出し
# ---------------------------------------------------------------------------
def export_scene(path, folder, options, view):
    """1 シーン分。途中の様子の文字を yield する（UI はその間に画面を更新し、中止を受け付ける）。
    最後に dict(layers, frames, cameras, notes) を yield する。"""
    yield "開いています"
    notes = []
    problem = open_scene(path)
    if problem:
        notes.append("読み込みのエラーがありました: " + problem)
    crypto.show_layer(None)                                 # カメラ・解像度・範囲は元のレイヤーのもの
    cams = cameras(options.camera)
    numbers, note = frames(options.frames)
    if note:
        notes.append(note)
    if not numbers:
        raise PlayblastError("書き出すフレームがありません（範囲の始まりと終わりを確かめてください）")
    size = (cmds.getAttr("defaultResolution.width"), cmds.getAttr("defaultResolution.height"))

    yield "クリプトのレイヤーを用意しています"
    layers = crypto.ensure_characters(keep_existing=options.keep_existing)   # テクスチャの画像も、このパソコンのツールにつなぎ直す
    for l in layers:
        if l["empty"]:
            notes.append("%s: 見つからないコレクション %d 個" % (l["label"], len(l["empty"])))
        if l.get("missing"):
            notes.append("%s: テクスチャの画像がツールにないので黒く写ります（ツールを入れ直してください）: %s"
                         % (l["layer"], l["missing"]))
    notes += prepare_scene(options.antialias)
    for cam in cams:
        notes += prepare_camera(cam)

    n = 0
    for cam in cams:
        base = os.path.join(folder, files.safe_folder(_short(_transform(cam)))) if len(cams) > 1 else folder
        for l in layers:
            n += 1
            yield "書き出しています %d/%d: %s（%d フレーム）" % (n, len(cams) * len(layers), l["layer"], len(numbers))
            crypto.show_layer(l["layer"])
            view.setup(cam)
            target = os.path.join(base, l["layer"])
            part = files.part_folder(target)
            view.playblast(os.path.join(part, l["layer"]).replace("\\", "/"), numbers, size)
            done = files.count_frames(part, l["layer"])
            if done != len(numbers):
                files.discard(part)
                raise PlayblastError("%s の書き出しが途中で止まりました（%d/%d フレーム）" % (l["layer"], done, len(numbers)))
            files.commit(part, target, l["layer"], numbers)
    yield dict(layers=layers, frames=len(numbers), cameras=[_short(_transform(c)) for c in cams], size=size, notes=notes)


def result_text(result):
    """1 シーンの結果の 1 行。"""
    made = sum(l["made"] for l in result["layers"])
    kept = len(result["layers"]) - made
    how = "・".join((["%d 個は新しく作成" % made] if made else []) + (["%d 個はシーンにあったもの" % kept] if kept else []))
    cams = "・カメラ %d 台" % len(result["cameras"]) if len(result["cameras"]) > 1 else ""
    return "書き出しました：レイヤー %d 個（%s）・%d フレーム%s" % (len(result["layers"]), how, result["frames"], cams)


def has_unsaved_work():
    """いまのシーンに、失うと困る変更があるか。名前のない、オブジェクトが何もないシーンは数えない。"""
    if not cmds.file(query=True, modified=True):
        return False
    if cmds.file(query=True, sceneName=True):
        return True
    default = {_transform(c) for c in cmds.ls(type="camera", long=True) if cmds.camera(c, query=True, startupCamera=True)}
    return bool(set(cmds.ls(assemblies=True, long=True)) - default)


def run(scenes, options):
    """シーンを順に書き出す。(シーンの番号, 状態, 文字, 結果) を yield する。状態は 'work' / 'done' / 'error'。

    1 つのシーンで失敗しても次へ進む。終わったら（途中でやめたときも）新しい空のシーンにする
    （最後に開いたシーンに、書き出しのための変更が残っているので、まちがって上書き保存しないように）。"""
    check_create_crypto()
    names = {}                                  # 選んだものだけでなくフォルダの全部から決める（選び方で名前が変わらない）
    for folder in {os.path.dirname(p) for p in scenes}:
        names.update(files.folder_names(files.find_scenes(folder)))
    try:
        with View(options.dg) as view:
            for i, path in enumerate(scenes):
                try:
                    for ev in export_scene(path, os.path.join(options.output, names[path]), options, view):
                        if isinstance(ev, dict):
                            yield i, "done", result_text(ev), ev
                        else:
                            yield i, "work", ev, None
                except (PlayblastError, crypto.CryptoError) as exc:
                    yield i, "error", str(exc), None
                except Exception as exc:             # 思わぬエラーでも、残りのシーンは続ける
                    import traceback
                    traceback.print_exc()
                    yield i, "error", "エラー: %s（くわしくはスクリプトエディタ）" % str(exc).strip(), None
    finally:
        cmds.file(new=True, force=True)
