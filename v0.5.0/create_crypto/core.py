# -*- coding: utf-8 -*-
"""キャラクターごとの固定のルールから、クリプトマットのようなレンダーレイヤーを作る（Render Setup）。

1 つのレンダーレイヤーの中に、ルールのコレクションごとにコレクションを作り、
マテリアルオーバーライドでサーフェスシェーダー（コレクションごとに決まった色）を当てる。

- ルールは create_crypto/rules/<キャラクター>.json（ツールに入れてある固定のもの）。
  リグの一番上のノード（root）からの相対パスで、どのオブジェクトがどのコレクションかを決めてある。
  シーンにディスプレイレイヤーがなくても作れる。
- リファレンスでも、直接開いても使える。ネームスペースには頼らない（ネームスペースの名前は決まっていない。
  なしで読まれて、Maya が番号や接頭辞を付けた leopard_rig1・abc_leopard_rig も見つける）。
- キャラクターの名前は、リファレンス元のシーンの名前（'SnowLeopard_Rig_ok_V03.ma' -> 'SnowLeopard_Rig_ok_V03'）。
- どの形状がどのコレクションかは、形状から親へたどって最初に見つかったルールのもの
  （グループがコレクション A、その中の子が B なら、子は B）。
- 作る処理は 1 回の取り消し（Ctrl+Z）で全部戻る。
"""
from __future__ import annotations

import glob
import json
import os
import re

import maya.cmds as cmds

from . import palette

SHAPE_TYPES = ("mesh", "nurbsSurface", "subdiv")
NODE_PREFIX = "crypto"
OTHERS = "others"
DEFAULT_LAYER_NAME = "crypto"
KEY_ATTR = "ogCryptoKey"          # 作ったシェーダーに付ける印（どのコレクションの色か）
TAG_ATTR = "ogCryptoCharacters"   # 作ったレンダーレイヤーに付ける印（どのキャラクターか）
TAG_SEP = "・"
RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules")
TEXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures")   # テクスチャで分けるクリプトの画像（ツールに同封）
TEX_ATTR = "ogCryptoTexture"      # テクスチャのレンダーレイヤーに付ける印（テクスチャの名前）
TEXFILE_ATTR = "ogCryptoTextureFile"   # テクスチャのファイルノードに付ける印（textures/ の中の画像の名前）
TEX_SEP = "/"                     # 'SL:Face_layer/FaceMask'（テクスチャで分けるクリプトの名前）


class CryptoError(RuntimeError):
    """利用者に見せるエラー（日本語）。"""


# ---------------------------------------------------------------------------
# ルール
# ---------------------------------------------------------------------------
def load_rules(folder=RULES_DIR):
    """ツールに入っているルール（rules/*.json）の一覧。"""
    out = []
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        with open(path, encoding="utf-8") as f:
            rule = json.load(f)
        rule["file"] = os.path.basename(path)
        out.append(rule)
    return out


def _strip_ns(component, ns):
    return component[len(ns) + 1:] if ns and component.startswith(ns + ":") else component


def _shapes_under(node):
    # listRelatives の noIntermediate は、Maya 2023 では allDescendents と一緒だと効かないので、自分で除く
    out = [node] if cmds.objectType(node) in SHAPE_TYPES else []
    out += cmds.listRelatives(node, allDescendents=True, fullPath=True, type=list(SHAPE_TYPES)) or []
    return [s for s in out if not cmds.getAttr(s + ".intermediateObject")]


def _owned_shapes(owner, stop):
    """{ノードのフルパス: キー} -> {キー: [形状のフルパス]}。形状から親へたどって最初のもの（stop で止まる）。"""
    result = {k: [] for k in set(owner.values())}
    seen = set()
    for node in owner:
        for shape in _shapes_under(node):
            if shape in seen:
                continue
            seen.add(shape)
            path = shape
            while path and path not in owner and path != stop:
                path = path.rsplit("|", 1)[0]
            if path in owner:
                result[owner[path]].append(shape)
    for k in result:
        result[k].sort()
    return result


MIN_MATCH = 0.5      # root と同じ名前のノードを、そのキャラクターとみなすのに要る、見つかったメンバーの割合


def _loose(component):
    """名前の中のネームスペースの番号を取る（'SnowLeopard1:Hair_Geo' -> 'SnowLeopard:Hair_Geo'）。
    同じリグをネームスペースなしで 2 回読むと、Maya がリグの中のネームスペースに番号を付ける。"""
    ns, _sep, leaf = component.rpartition(":")
    return ":".join([re.sub(r"\d+$", "", n) for n in ns.split(":")] + [leaf]) if ns else leaf


def _bare(component, prefix):
    """接頭辞とネームスペースを取る（'abc_Hair_Geo' -> 'Hair_Geo'、'SnowLeopard:Hair_Geo' -> 'Hair_Geo'）。
    接頭辞を付けて読むと、Maya はリグの中のネームスペースをなくす。"""
    leaf = palette.strip_namespace(component)
    return leaf[len(prefix):] if prefix and leaf.startswith(prefix) else leaf


def _find_members(members, root, ns, prefix):
    """root の下からルールのメンバーを探す。{メンバー: フルパス}（見つかったものだけ）。

    名前がそのままのものを先に、なければネームスペースの番号だけ違うもの、接頭辞の付いたもの。"""
    paths = cmds.listRelatives(root, allDescendents=True, fullPath=True) or []
    rel = [([_strip_ns(c, ns) for c in d[len(root) + 1:].split("|")], d) for d in paths]
    found = {}
    keys = [lambda c: c, _loose]
    if prefix:
        keys.append(lambda c: _bare(c, prefix))
    for key in keys:
        rest = [m for m in members if m not in found]
        if not rest:
            break
        table, used = {}, set(found.values())
        for parts, d in rel:
            if d not in used:
                table.setdefault("|".join(key(c) for c in parts), d)
        for m in rest:
            d = table.get("|".join(key(c) for c in m.split("|")))
            if d is not None and d not in used:
                found[m] = d
                used.add(d)
    return found


def instances(rule, transforms=None):
    """シーンの中の、そのルールのキャラクター。[(root のフルパス, ネームスペース, {メンバー: フルパス})]。

    root の名前（'Group' など）はほかのリグにもありうるので、ルールのメンバーが MIN_MATCH 以上
    見つかったものだけをそのキャラクターとみなす。Maya が番号や接頭辞を付けた root も探す。"""
    members = [m for c in rule["collections"] for m in c["members"]]
    members += [m for c in rule["collections"] for t in c.get("textures", []) for m in t["members"] if m not in members]
    name = re.compile(r"^(.*_)?%s\d*$" % re.escape(rule["root"]))
    found = []
    for r in cmds.ls(type="transform", long=True) if transforms is None else transforms:
        leaf = r.rsplit("|", 1)[-1]
        m = name.match(palette.strip_namespace(leaf))
        if not m:
            continue
        ns = palette.namespace_of(leaf)
        nodes = _find_members(members, r, ns, m.group(1) or "")
        if len(nodes) < MIN_MATCH * len(members):
            continue
        found.append((r, ns, nodes))
    return sorted(found, key=lambda x: (x[1] != "", x[1].lower(), x[0]))


def match_rule(rule, root, nodes):
    """1 体分。{コレクション: (形状の一覧, 見つからないメンバーの一覧)}。nodes は instances のもの。"""
    owner, missing = {}, {}
    for col in rule["collections"]:
        missing[col["name"]] = [m for m in col["members"] if m not in nodes]
        owner.update({nodes[m]: col["name"] for m in col["members"] if m in nodes})
    shapes = _owned_shapes(owner, root)
    return {c["name"]: (shapes.get(c["name"], []), missing[c["name"]]) for c in rule["collections"]}


def scene_of(node):
    """ノードのリファレンス元のシーン。(パス, 同じファイルの何番目のリファレンスか)。リファレンスでなければ ('', 0)。"""
    if not cmds.referenceQuery(node, isNodeReferenced=True):
        return "", 0
    copy = re.search(r"\{(\d+)\}$", cmds.referenceQuery(node, filename=True))
    return cmds.referenceQuery(node, filename=True, withoutCopyNumber=True), int(copy.group(1)) if copy else 0


def _name_characters(chars):
    """1 体ごとの名前（label）を決める。chars: [{root, character, scene, copy}]。

    リファレンス元のシーンの名前（拡張子なし）。リファレンスでないとき（リグを直接開いた・インポートした）は、
    開いているシーンがキャラクターのシーンとはかぎらないので、ルールの名前。
    同じシーンが何体もいるときは 2 体目から _2、_3（リファレンスした順）。"""
    used = set()
    for ch in sorted(chars, key=lambda c: (c["copy"], c["scene"].lower(), len(c["root"]), c["root"])):
        name = os.path.splitext(os.path.basename(ch["scene"]))[0]
        if not re.search(r"[0-9A-Za-z]", name):      # 日本語だけの名前などは、レイヤーの名前にすると何も残らない
            name = ch["character"]
        label, n = name, 1
        while safe(label).lower() in used:
            n += 1
            label = "%s_%d" % (name, n)
        used.add(safe(label).lower())
        ch["label"] = label


def group_info(rules=None):
    """UI 用の一覧。[{layer, label, character, scene, namespace, base, root, shapes, missing, color, textures}]。

    layer はグループの名前（'<キャラクターの名前>:Hair_Layer'）。label はキャラクターの名前（リファレンス元のシーンの名前）。
    色：ルールに決めてある色。同じキャラクターが何体いても、どの 1 体も同じ色（キャラクターごとにレンダーレイヤーが別）。
    色を決めていないコレクションだけ、ほかと重ならない色をシーンの全部から決める（選び方で色は変わらない）。"""
    rules = load_rules() if rules is None else rules
    transforms = cmds.ls(type="transform", long=True) or []
    chars = []
    for rule in rules:
        for root, ns, nodes in instances(rule, transforms):
            scene, copy = scene_of(root)
            chars.append(dict(root=root, character=rule["character"], namespace=ns, scene=scene, copy=copy,
                              rule=rule, nodes=nodes))
    _name_characters(chars)
    groups, fixed = [], {}
    for ch in chars:
        matched = match_rule(ch["rule"], ch["root"], ch["nodes"])
        for col in ch["rule"]["collections"]:
            shapes, missing = matched[col["name"]]
            layer = "%s:%s" % (ch["label"], col["name"])
            groups.append(dict(layer=layer, label=ch["label"], character=ch["character"], scene=ch["scene"],
                               namespace=ch["namespace"], base=col["name"], root=ch["root"], shapes=shapes,
                               missing=missing, textures=_texture_info(col, layer, shapes, ch["nodes"])))
            if col.get("color"):
                fixed[layer] = col["color"]
    colors = palette.assign([g["layer"] for g in groups if g["layer"] not in fixed], reserved=list(fixed.values()))
    colors.update(fixed)
    for g in groups:
        g["color"] = colors[g["layer"]]
    return groups


def _texture_info(col, layer, shapes, nodes):
    """コレクションの中の、テクスチャで分けるクリプト（顔のマスクなど）。[{layer, name, file, exists, placeholder, shapes}]。
    グラデーションがあるので、色のクリプトには混ぜず、キャラクターごとに別のレンダーレイヤーで画像のまま出す。
    file：このパソコンのツールの textures/ の中の画像（exists：あるか）。
    shapes：そのテクスチャを貼る形状（コレクションの形状のうち、members の下のもの）。"""
    out = []
    for t in col.get("textures", []):
        under = set(s for m in t["members"] if m in nodes for s in _shapes_under(nodes[m]))
        path = texture_path(t["file"])
        out.append(dict(layer=layer + TEX_SEP + t["name"], name=t["name"], file=path, exists=os.path.isfile(path),
                        placeholder=bool(t.get("placeholder")), shapes=[s for s in shapes if s in under]))
    return out


def texture_path(name):
    """ツールに同封した画像のパス（このパソコンでツールがある場所の textures/ の中）。"""
    return os.path.join(TEXTURES_DIR, name).replace("\\", "/")


# ---------------------------------------------------------------------------
# ルールを作る（開発用：ディスプレイレイヤーのある参考シーンから）
# ---------------------------------------------------------------------------
def rule_from_display_layers(character, root, layers, source="", reserved=()):
    """参考シーンのディスプレイレイヤーから、ルールの dict を作る。layers は使うレイヤー（並び順）。

    メンバーは root（ネームスペースなしで開いたリグ）からの相対パス。
    コレクションごとの色も決めて入れる（reserved：ほかのキャラクターのルールで使っている色。それとは別の色にする）。"""
    roots = cmds.ls(root, long=True, type="transform") or []
    if len(roots) != 1:
        raise CryptoError("root「%s」が 1 つではありません: %s" % (root, roots))
    rp = roots[0]
    cols = []
    for layer in layers:
        members = []
        for m in cmds.ls(cmds.editDisplayLayerMembers(layer, query=True, fullNames=True) or [], long=True) or []:
            if not m.startswith(rp + "|"):
                raise CryptoError("レイヤー %s の %s が root の下にありません" % (layer, m))
            members.append(m[len(rp) + 1:])
        cols.append(dict(name=palette.strip_namespace(layer), members=sorted(members)))
    colors = palette.assign([c["name"] for c in cols], reserved=reserved)
    for c in cols:
        c["color"] = colors[c["name"]]
    return dict(character=character, root=palette.strip_namespace(root), source=source, collections=cols)


# ---------------------------------------------------------------------------
# 名前
# ---------------------------------------------------------------------------
def safe(name):
    """Maya のノード名に使える形にする（':' などを '_' に）。"""
    s = re.sub(r"[^0-9A-Za-z_]", "_", name)
    return ("_" + s) if s[:1].isdigit() else s


def node_base(layer):
    """'SL:Hair_Layer' -> 'crypto_SL_Hair_Layer'。"""
    return "%s_%s" % (NODE_PREFIX, safe(layer))


def color_table(infos):
    """色の一覧の文字（コンポジット用）。1 行に「コレクション<TAB>#rrggbb<TAB>R G B」。"""
    lines = ["# %s: collection\thex\tR G B (0-1)" % NODE_PREFIX, "others\t%s\t0 0 0" % palette.BACKGROUND]
    for i in infos:
        r, g, b = palette.hex_to_rgb(i["color"])
        lines.append("%s\t%s\t%.4f %.4f %.4f" % (i["layer"], i["color"], r, g, b))
        for t in i.get("textures", []):
            lines.append("%s\ttexture\t(%s のレイヤー。白黒のマスク)" % (t["layer"], t["name"]))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Render Setup
# ---------------------------------------------------------------------------
def _rs():
    if not cmds.mayaHasRenderSetup():
        raise CryptoError("このシーンは古いレンダーレイヤー（Legacy Render Layers）を使っています。\n"
                          "Render Setup に切り替えてから使ってください（環境設定 > レンダリング）。")
    import maya.app.renderSetup.model.renderSetup as renderSetup
    return renderSetup.instance()


def _has_layers():
    """Render Setup がもうあるか。なければ _rs() を呼ばない
    （呼ぶとノードができて、見ているだけなのにシーンが「変更あり」になる）。"""
    return not cmds.mayaHasRenderSetup() or bool(cmds.ls(type="renderSetup"))


def find_render_layer(name):
    """名前（'rs_' なし）のレンダーレイヤー。なければ None。"""
    if not _has_layers():
        return None
    for l in _rs().getRenderLayers():
        if l.name() == name:
            return l
    return None


def _check_layer_name(name):
    name = (name or "").strip()
    if not name:
        raise CryptoError("レンダーレイヤーの名前を入れてください。")
    if not re.match(r"^[A-Za-z_][0-9A-Za-z_]*$", name):
        raise CryptoError("レンダーレイヤーの名前には、半角の英数字と _ だけを使ってください（先頭は数字以外）: %s" % name)
    return name


def _shader(key, hex_color):
    """色のサーフェスシェーダーと、そのシェーディンググループ（あれば使い直す）。"""
    base = node_base(key) if key != OTHERS else "%s_%s" % (NODE_PREFIX, OTHERS)
    ss, sg = base + "_SS", base + "_SG"
    if not (cmds.objExists(ss) and cmds.objectType(ss) == "surfaceShader"):
        ss = cmds.shadingNode("surfaceShader", asShader=True, name=ss)
    if not cmds.attributeQuery(KEY_ATTR, node=ss, exists=True):
        cmds.addAttr(ss, longName=KEY_ATTR, dataType="string")
    cmds.setAttr(ss + "." + KEY_ATTR, key, type="string")
    for src in cmds.listConnections(ss + ".outColor", source=True, destination=False, plugs=True) or []:
        cmds.disconnectAttr(src, ss + ".outColor")          # 前にテクスチャをつないだシェーダー
    cmds.setAttr(ss + ".outColor", *palette.hex_to_rgb(hex_color), type="double3")
    if not (cmds.objExists(sg) and cmds.objectType(sg) == "shadingEngine"):
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=sg)
    if not cmds.isConnected(ss + ".outColor", sg + ".surfaceShader"):
        cmds.connectAttr(ss + ".outColor", sg + ".surfaceShader", force=True)
    return ss, sg


def _texture_shader(key, path):
    """テクスチャ（マスクの画像）をそのまま出すサーフェスシェーダー。グラデーションも残す。
    ファイルノードには画像の名前の印を付ける（別のパソコンで開いたときに relink_textures でつなぎ直す）。"""
    ss, sg = _shader(key, palette.BACKGROUND)
    fn = node_base(key) + "_file"
    if not (cmds.objExists(fn) and cmds.objectType(fn) == "file"):
        fn = cmds.shadingNode("file", asTexture=True, name=fn)
    if not cmds.attributeQuery(TEXFILE_ATTR, node=fn, exists=True):
        cmds.addAttr(fn, longName=TEXFILE_ATTR, dataType="string")
    cmds.setAttr(fn + "." + TEXFILE_ATTR, os.path.basename(path), type="string")
    cmds.setAttr(fn + ".fileTextureName", path, type="string")
    cmds.setAttr(fn + ".ignoreColorSpaceFileRules", True)
    cmds.setAttr(fn + ".colorSpace", "sRGB", type="string")     # モデラーの画像の色空間（書き出しでは色の管理を切るので値のまま）
    cmds.setAttr(fn + ".defaultColor", 0, 0, 0, type="double3")
    cmds.connectAttr(fn + ".outColor", ss + ".outColor", force=True)
    return ss, sg


def texture_nodes():
    """このツールが作ったテクスチャのファイルノード。[(ノード, 画像の名前)]。"""
    return [(fn, cmds.getAttr(fn + "." + TEXFILE_ATTR) or "") for fn in cmds.ls(type="file") or []
            if cmds.attributeQuery(TEXFILE_ATTR, node=fn, exists=True)]


def relink_textures():
    """作ったテクスチャのレイヤーの画像を、このパソコンのツールの textures/ につなぎ直す。
    ツールの場所は人・パソコン・版で違う（パソコン A でレイヤーを作り、パソコン B で書き出す、など）ので、
    レイヤーを作る・使う前に呼ぶ。取り消しの記録には入れない。
    戻り値: dict(fixed=[つなぎ直したノード], missing=[このパソコンにない画像の名前])。"""
    fixed, missing = [], []
    nodes = texture_nodes()
    if not nodes:
        return dict(fixed=fixed, missing=missing)
    undo = cmds.undoInfo(query=True, state=True)
    if undo:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        for fn, name in nodes:
            path = texture_path(name)
            if not name or not os.path.isfile(path):
                missing.append(name or fn)
                continue
            now = cmds.getAttr(fn + ".fileTextureName") or ""
            if os.path.normcase(os.path.normpath(now)) != os.path.normcase(os.path.normpath(path)):
                if cmds.getAttr(fn + ".fileTextureName", lock=True):
                    cmds.setAttr(fn + ".fileTextureName", lock=False)
                cmds.setAttr(fn + ".fileTextureName", path, type="string")
                fixed.append(fn)
    finally:
        if undo:
            cmds.undoInfo(stateWithoutFlush=True)
    return dict(fixed=fixed, missing=sorted(set(missing)))


def _set_autokey(state):
    """オートキーを切り替える（取り消しの記録には入れない）。"""
    undo = cmds.undoInfo(query=True, state=True)
    if undo:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        cmds.autoKeyframe(state=state)
    finally:
        if undo:
            cmds.undoInfo(stateWithoutFlush=True)


def _delete_render_layer(rs, layer):
    import maya.app.renderSetup.model.renderLayer as renderLayer
    if rs.getVisibleRenderLayer() is layer or rs.getVisibleRenderLayer().name() == layer.name():
        rs.switchToLayer(rs.getDefaultRenderLayer())
    rs.detachRenderLayer(layer)
    renderLayer.delete(layer)


class _Transaction(object):
    """シーンを変える処理を 1 回の取り消しにまとめる。選択を戻し、オートキーを止める。途中で失敗したら作る前に戻す。"""

    def __enter__(self):
        self.selection = cmds.ls(selection=True, long=True) or []
        self.autokey = cmds.autoKeyframe(query=True, state=True)
        _set_autokey(False)
        cmds.undoInfo(openChunk=True, chunkName="create_crypto")
        return self

    def __exit__(self, exc_type, exc, tb):
        try:                                   # 選択を元に戻す（取り消しの 1 回にまとめるので chunk の中で）
            if self.selection:
                cmds.select(self.selection, replace=True)
            else:
                cmds.select(clear=True)
        except (RuntimeError, ValueError):
            pass
        cmds.undoInfo(closeChunk=True)
        if exc_type is not None and cmds.undoInfo(query=True, state=True):
            try:                               # 途中で失敗したら、作る前の状態に戻す
                cmds.undo()
            except RuntimeError:
                pass
        _set_autokey(self.autokey)
        return False


def _make_layer(rs, layer_name, groups, black_others, tag, short_names):
    """レンダーレイヤーを 1 つ作る（chunk の中で呼ぶ）。同じ名前があれば作り直す。"""
    import maya.app.renderSetup.model.typeIDs as typeIDs
    import maya.app.renderSetup.model.selector as selector
    report = dict(layer=layer_name, collections=[], empty=[], replaced=False, characters=tag)
    old = find_render_layer(layer_name)
    if old is not None:
        _delete_render_layer(rs, old)
        report["replaced"] = True
    rl = rs.createRenderLayer(layer_name)
    node = rl.name()
    if not cmds.attributeQuery(TAG_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=TAG_ATTR, dataType="string")
    cmds.setAttr(node + "." + TAG_ATTR, tag, type="string")

    if black_others:
        col = rl.createCollection("%s_%s" % (layer_name, OTHERS))
        col.getSelector().setPattern("*")
        _ss, sg = _shader(OTHERS, palette.BACKGROUND)
        col.createOverride(col.name() + "_mat", typeIDs.materialOverride).setMaterial(sg)

    for info in groups:
        if not info["shapes"]:
            report["empty"].append(info["layer"])
            continue
        col = rl.createCollection("%s_%s" % (layer_name, safe(info["base"] if short_names else info["layer"])))
        sel = col.getSelector()
        sel.setFilterType(selector.Filters.kShapes)
        sel.setStaticSelection(" ".join(info["shapes"]))
        _ss, sg = _shader(info["layer"], info["color"])
        col.createOverride(col.name() + "_mat", typeIDs.materialOverride).setMaterial(sg)
        report["collections"].append((info["layer"], col.name(), info["color"], len(info["shapes"])))
    return rl, report


def _make_texture_layer(rs, layer_name, tex, tag):
    """テクスチャのレンダーレイヤーを 1 つ作る（chunk の中で呼ぶ）。テクスチャを貼る形状だけが白黒の画像のまま写り、
    ほかは全部黒（手前にあるものは、そのまま隠す）。同じ名前があれば作り直す。"""
    import maya.app.renderSetup.model.typeIDs as typeIDs
    import maya.app.renderSetup.model.selector as selector
    report = dict(layer=layer_name, collections=[], empty=[], replaced=False, characters=tag, texture=tex["name"])
    old = find_render_layer(layer_name)
    if old is not None:
        _delete_render_layer(rs, old)
        report["replaced"] = True
    rl = rs.createRenderLayer(layer_name)
    node = rl.name()
    for attr, value in ((TAG_ATTR, tag), (TEX_ATTR, tex["name"])):
        if not cmds.attributeQuery(attr, node=node, exists=True):
            cmds.addAttr(node, longName=attr, dataType="string")
        cmds.setAttr(node + "." + attr, value, type="string")
    col = rl.createCollection("%s_%s" % (layer_name, OTHERS))
    col.getSelector().setPattern("*")
    _ss, sg = _shader(OTHERS, palette.BACKGROUND)
    col.createOverride(col.name() + "_mat", typeIDs.materialOverride).setMaterial(sg)
    if not tex["shapes"]:
        report["empty"].append(tex["layer"])
        return rl, report
    col = rl.createCollection("%s_%s" % (layer_name, safe(tex["name"])))
    sel = col.getSelector()
    sel.setFilterType(selector.Filters.kShapes)
    sel.setStaticSelection(" ".join(tex["shapes"]))
    _ss, sg = _texture_shader(tex["layer"], tex["file"])
    col.createOverride(col.name() + "_mat", typeIDs.materialOverride).setMaterial(sg)
    report["collections"].append((tex["layer"], col.name(), "texture", len(tex["shapes"])))
    return rl, report


def _no_character(rules):
    return CryptoError("このシーンには、ルールのキャラクターがいません（%s）。"
                       % "、".join("%s: %s" % (r["character"], r["root"]) for r in (rules or load_rules())))


def build(layer_name=DEFAULT_LAYER_NAME, layers=None, black_others=True, switch=True, replace=True, rules=None):
    """シーンの全部のキャラクター（または layers で選んだグループ）を 1 つのレンダーレイヤーに作る。
    同じ部位はキャラクターが違っても同じ色なので、キャラクターを分けたいときは build_characters を使う。

    layer_name: レンダーレイヤーの名前。
    layers: 使うグループの名前（group_info の layer。省くと全部）。色はシーンの全部のグループから決まる。
    black_others: ほかのオブジェクトを黒にする（パターン * のコレクション）。
    switch: 作ったレイヤーに切り替える。
    replace: 同じ名前のレンダーレイヤーがあれば作り直す（False ならエラー）。
    rules: 使うルール（省くとツールに入っているもの）。
    戻り値: {"layer", "collections": [(グループ, コレクション, 色, 形状の数)], "empty": [...], "replaced", "characters"}
    """
    layer_name = _check_layer_name(layer_name)
    rs = _rs()
    infos = {i["layer"]: i for i in group_info(rules)}
    if layers is None:
        layers = list(infos)
    missing = [l for l in layers if l not in infos]
    if missing:
        raise CryptoError("シーンにないコレクションです: %s" % ", ".join(missing))
    if not infos:
        raise _no_character(rules)
    if not layers and not black_others:
        raise CryptoError("コレクションを 1 つ以上選んでください。")
    if find_render_layer(layer_name) is not None and not replace:
        raise CryptoError("レンダーレイヤー「%s」はもうあります。" % layer_name)
    groups = [infos[l] for l in layers]
    tag = TAG_SEP.join(dict.fromkeys(g["label"] for g in groups))
    with _Transaction():
        rl, report = _make_layer(rs, layer_name, groups, black_others, tag, short_names=False)
        if switch:
            rs.switchToLayer(rl)
    return report


# ---------------------------------------------------------------------------
# キャラクターごと
# ---------------------------------------------------------------------------
def characters(infos):
    """group_info の一覧をキャラクター（1 体）ごとにまとめる。[{root, label, character, scene, namespace, groups}]。"""
    out = {}
    for g in infos:
        ch = out.setdefault(g["root"], dict(root=g["root"], label=g["label"], character=g["character"], scene=g["scene"],
                                            namespace=g["namespace"], groups=[]))
        ch["groups"].append(g)
    return sorted(out.values(), key=lambda c: (c["label"].lower(), c["root"]))


def layer_name_for(prefix, ch):
    """キャラクターのレンダーレイヤーの名前。'crypto_<キャラクターの名前>'（'crypto_SnowLeopard_Rig_ok_V03'）。
    ノードの名前に使えない文字は '_' にする（'chara.v03' -> 'crypto_chara_v03'）。"""
    return "%s_%s" % (prefix, safe(ch["label"]))


def texture_layer_name(prefix, ch, tex):
    """テクスチャのレンダーレイヤーの名前。'crypto_<キャラクターの名前>_<テクスチャ>'（'crypto_SnowLeopard_Rig_Cheek'）。"""
    return "%s_%s" % (layer_name_for(prefix, ch), safe(tex["name"]))


def textures_of(ch):
    """キャラクターのテクスチャで分けるクリプト（group_info の textures をまとめたもの）。"""
    return [t for g in ch["groups"] for t in g.get("textures", [])]


def build_characters(roots, prefix=DEFAULT_LAYER_NAME, layers=None, black_others=True, switch=True, rules=None,
                     textures=None):
    """キャラクター（root。characters() の root）ごとにレンダーレイヤーを 1 つずつ作る（同じ名前があれば作り直す）。
    テクスチャで分けるクリプト（チークなど）は、キャラクターごとに別のレンダーレイヤー（texture_layer_name）。

    layers: 使うグループの名前（省くと、そのキャラクターの全部）。
    textures: 作るテクスチャ（group_info の textures の layer。省くと、そのキャラクターの全部）。
    switch: 作ったあと、最初のキャラクターのレイヤーに切り替える。
    1 回の取り消しで全部戻る。戻り値: レイヤーごとの report の一覧。"""
    prefix = _check_layer_name(prefix)
    rs = _rs()
    infos = group_info(rules)
    if not infos:
        raise _no_character(rules)
    chars = {c["root"]: c for c in characters(infos)}
    if not roots:
        raise CryptoError("レイヤーを作るキャラクターを選んでください。")
    unknown = [r for r in roots if r not in chars]
    if unknown:
        raise CryptoError("ルールのキャラクターではありません: %s" % ", ".join(unknown))
    plan = []
    for r in roots:
        ch = chars[r]
        groups = [g for g in ch["groups"] if layers is None or g["layer"] in layers]
        if not groups and not black_others:
            raise CryptoError("%s のコレクションを 1 つ以上選んでください。" % ch["label"])
        texs = [t for t in textures_of(ch) if textures is None or t["layer"] in textures]
        plan.append((ch, groups, texs))
    relink_textures()                                   # 前に作ったテクスチャのレイヤーも、このパソコンの画像に
    reports = []
    with _Transaction():
        first = None
        for ch, groups, texs in plan:
            rl, report = _make_layer(rs, layer_name_for(prefix, ch), groups, black_others, ch["label"], short_names=True)
            first = first or rl
            reports.append(report)
            for t in texs:
                reports.append(_make_texture_layer(rs, texture_layer_name(prefix, ch, t), t, ch["label"])[1])
        if switch and first is not None:
            rs.switchToLayer(first)
    return reports


def ensure_characters(keep_existing=True, prefix=DEFAULT_LAYER_NAME, rules=None):
    """シーンの全部のキャラクターに、クリプトのレンダーレイヤーがあるようにする（ほかのツールから呼ぶ入口）。

    keep_existing: もうレイヤーがあるキャラクターは作らずにそれを使う。False なら全部作り直す。
    テクスチャのレイヤー（チークなど）も同じ（色のレイヤーがあって、テクスチャのレイヤーだけないときは、それだけ作る）。
    テクスチャの画像は、このパソコンのツールの textures/ につなぎ直す（relink_textures。別のパソコンで作ったレイヤーでも写る）。
    レイヤーの切り替えはしない。戻り値: [{layer, label, made, empty, texture, missing}]（キャラクターの順。色のレイヤーのあとに、
    そのキャラクターのテクスチャのレイヤー。made は今作ったか。texture はテクスチャの名前、色のレイヤーは ""。
    missing：テクスチャの画像がこのパソコンのツールにないとき、そのパス（写らない）。ほかは ""）。"""
    rs_prefix = _check_layer_name(prefix)
    _rs()
    chars = characters(group_info(rules))
    if not chars:
        raise _no_character(rules)
    relink_textures()
    tagged = {(l["characters"], l["texture"]): l["name"] for l in crypto_layers()}   # 名前の頭を変えて作ったものも見つける
    out, todo, todo_tex = [], [], []
    for ch in chars:
        wants = [("", layer_name_for(rs_prefix, ch), None)] + \
            [(t["name"], texture_layer_name(rs_prefix, ch, t), t) for t in textures_of(ch)]
        for tex, name, t in wants:
            have = name if find_render_layer(name) is not None else tagged.get((ch["label"], tex))
            if not (keep_existing and have):
                have = None
                if t is None:
                    todo.append(ch["root"])
                elif ch["root"] not in todo:
                    todo_tex.append((ch, t))
            out.append(dict(layer=have or name, label=ch["label"], made=have is None, empty=[], texture=tex,
                            missing="" if t is None or t["exists"] else t["file"]))
    reports = {}
    if todo:
        for r in build_characters(todo, prefix=rs_prefix, switch=False, rules=rules):
            reports[r["layer"]] = r
    if todo_tex:
        with _Transaction():
            for ch, t in todo_tex:
                r = _make_texture_layer(_rs(), texture_layer_name(rs_prefix, ch, t), t, ch["label"])[1]
                reports[r["layer"]] = r
    for o in out:
        if o["made"]:
            o["empty"] = reports[o["layer"]]["empty"]
    return out


# ---------------------------------------------------------------------------
# 作ったレイヤー
# ---------------------------------------------------------------------------
def crypto_layers():
    """このツールで作ったレンダーレイヤー。[{name, characters, collections, visible, texture}]。
    texture：テクスチャのレイヤーならテクスチャの名前（色のレイヤーは ""）。"""
    if not _has_layers():
        return []
    rs = _rs()
    visible = rs.getVisibleRenderLayer().name()
    out = []
    for l in rs.getRenderLayers():
        node = l.name()
        if not cmds.attributeQuery(TAG_ATTR, node=node, exists=True):
            continue
        cols = [c.name() for c in l.getCollections() if not c.name().endswith("_" + OTHERS)]
        tex = cmds.getAttr(node + "." + TEX_ATTR) or "" if cmds.attributeQuery(TEX_ATTR, node=node, exists=True) else ""
        out.append(dict(name=node, characters=cmds.getAttr(node + "." + TAG_ATTR) or "", collections=len(cols),
                        visible=node == visible, texture=tex))
    return out


def show_layer(name=None):
    """レンダーレイヤーに切り替える（None は元のレイヤー masterLayer）。"""
    rs = _rs()
    rs.switchToLayer(rs.getDefaultRenderLayer() if name is None else find_render_layer(name))


def delete_layers(names):
    """作ったレンダーレイヤーを消す（1 回の取り消しで戻る）。シェーダーは残す（ほかのレイヤーでも使う）。"""
    rs = _rs()
    layers = [find_render_layer(n) for n in names]
    with _Transaction():
        for l in layers:
            if l is not None:
                _delete_render_layer(rs, l)
    return len([l for l in layers if l is not None])


def summary(report):
    """結果の 1 行（ステータス行用）。"""
    n = sum(c[3] for c in report["collections"])
    if report.get("texture"):
        return "テクスチャのレイヤー「%s」を%sました（%s。オブジェクト %d 個）" % (
            report["layer"], "作り直し" if report["replaced"] else "作り", report["texture"], n) + (
            "。シーンに見つかりませんでした" if report["empty"] else "")
    text = "レイヤー「%s」を%sました：コレクション %d 個（オブジェクト %d 個）" % (
        report["layer"], "作り直し" if report["replaced"] else "作り", len(report["collections"]), n)
    if report["empty"]:
        text += "。シーンに見つからないコレクション %d 個は飛ばしました" % len(report["empty"])
    return text
