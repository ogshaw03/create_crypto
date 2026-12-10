# -*- coding: utf-8 -*-
"""キャラクターごとの固定のルールから、クリプトマットのようなレンダーレイヤーを作る（Render Setup）。

1 つのレンダーレイヤーの中に、ルールのコレクションごとにコレクションを作り、
マテリアルオーバーライドでサーフェスシェーダー（コレクションごとに決まった色）を当てる。

- ルールは create_crypto/rules/<キャラクター>.json（ツールに入れてある固定のもの）。
  リグの一番上のノード（root）からの相対パスで、どのオブジェクトがどのコレクションかを決めてある。
  シーンにディスプレイレイヤーがなくても作れる。
- リファレンス（ネームスペース付き）でも、直接開いても使える。root のネームスペースだけを取り除いて照合する
  （リグの中のネームスペース SnowLeopard: などはそのまま）。同じリグが 2 体あれば、それぞれ別の色になる。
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
RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules")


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
    out = []
    if cmds.objectType(node) in SHAPE_TYPES and not cmds.getAttr(node + ".intermediateObject"):
        out.append(node)
    out += cmds.listRelatives(node, allDescendents=True, fullPath=True, noIntermediate=True,
                              type=list(SHAPE_TYPES)) or []
    return out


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


def instances(rule):
    """シーンの中の、そのルールのキャラクター。[(root のフルパス, ネームスペース)]。"""
    found = []
    for r in cmds.ls(rule["root"], recursive=True, long=True, type="transform") or []:
        ns = palette.namespace_of(r.rsplit("|", 1)[-1])
        found.append((r, ns))
    return sorted(found, key=lambda x: (x[1] != "", x[1].lower(), x[0]))


def match_rule(rule, root, ns):
    """1 体分。{コレクション: (形状の一覧, 見つからないメンバーの一覧)}。"""
    rel = {}
    for d in cmds.listRelatives(root, allDescendents=True, fullPath=True) or []:
        parts = d[len(root) + 1:].split("|")
        rel["|".join(_strip_ns(c, ns) for c in parts)] = d
    owner, missing = {}, {}
    for col in rule["collections"]:
        missing[col["name"]] = []
        for m in col["members"]:
            node = rel.get(m)
            if node is None:
                missing[col["name"]].append(m)
            else:
                owner[node] = col["name"]
    shapes = _owned_shapes(owner, root)
    return {c["name"]: (shapes.get(c["name"], []), missing[c["name"]]) for c in rule["collections"]}


def group_info(rules=None):
    """UI 用の一覧。[{layer, character, namespace, base, shapes, missing, color}]。

    layer はグループの名前（'Hair_Layer'、ネームスペースがあれば 'SL:Hair_Layer'）。
    色はシーンの全部のグループから決める（選び方で色は変わらない）。"""
    rules = load_rules() if rules is None else rules
    groups = []
    labels = set()
    for rule in rules:
        for root, ns in instances(rule):
            matched = match_rule(rule, root, ns)
            for col in rule["collections"]:
                name = col["name"]
                label = ("%s:%s" % (ns, name)) if ns else name
                if label in labels:                      # 別のキャラクターに同じ名前のコレクション
                    label = "%s:%s" % (rule["character"] if not ns else ns + ":" + rule["character"], name)
                labels.add(label)
                shapes, missing = matched[name]
                groups.append(dict(layer=label, character=rule["character"], namespace=ns, base=name,
                                   root=root, shapes=shapes, missing=missing, visible=True))
    colors = palette.assign([g["layer"] for g in groups])
    for g in groups:
        g["color"] = colors[g["layer"]]
    return groups


def namespaces(infos):
    """一覧に出てくるネームスペース（'' はネームスペースなし）。"""
    return sorted({i["namespace"] for i in infos}, key=lambda n: (n != "", n.lower()))


# ---------------------------------------------------------------------------
# ルールを作る（開発用：ディスプレイレイヤーのある参考シーンから）
# ---------------------------------------------------------------------------
def rule_from_display_layers(character, root, layers, source=""):
    """参考シーンのディスプレイレイヤーから、ルールの dict を作る。layers は使うレイヤー（並び順）。

    メンバーは root（ネームスペースなしで開いたリグ）からの相対パス。同じパスが 2 つあればエラー。"""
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


def find_render_layer(name):
    """名前（'rs_' なし）のレンダーレイヤー。なければ None。"""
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
    cmds.setAttr(ss + ".outColor", *palette.hex_to_rgb(hex_color), type="double3")
    if not (cmds.objExists(sg) and cmds.objectType(sg) == "shadingEngine"):
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=sg)
    if not cmds.isConnected(ss + ".outColor", sg + ".surfaceShader"):
        cmds.connectAttr(ss + ".outColor", sg + ".surfaceShader", force=True)
    return ss, sg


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


def build(layer_name=DEFAULT_LAYER_NAME, layers=None, black_others=True, switch=True, replace=True, rules=None):
    """レンダーレイヤーを作る。

    layer_name: レンダーレイヤーの名前。
    layers: 使うグループの名前（group_info の layer。省くと全部）。色はシーンの全部のグループから決まる。
    black_others: ほかのオブジェクトを黒にする（パターン * のコレクション）。
    switch: 作ったレイヤーに切り替える。
    replace: 同じ名前のレンダーレイヤーがあれば作り直す（False ならエラー）。
    rules: 使うルール（省くとツールに入っているもの）。
    戻り値: {"layer", "collections": [(グループ, コレクション, 色, 形状の数)], "empty": [...], "replaced"}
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
        raise CryptoError("このシーンには、ルールのキャラクターがいません（%s）。"
                          % "、".join("%s: %s" % (r["character"], r["root"]) for r in (rules or load_rules())))
    if not layers and not black_others:
        raise CryptoError("コレクションを 1 つ以上選んでください。")

    import maya.app.renderSetup.model.typeIDs as typeIDs
    import maya.app.renderSetup.model.selector as selector

    old = find_render_layer(layer_name)
    if old is not None and not replace:
        raise CryptoError("レンダーレイヤー「%s」はもうあります。" % layer_name)

    selection = cmds.ls(selection=True, long=True) or []
    report = dict(layer=layer_name, collections=[], empty=[], replaced=False)
    autokey = cmds.autoKeyframe(query=True, state=True)
    failed = False
    _set_autokey(False)
    cmds.undoInfo(openChunk=True, chunkName="create_crypto")
    try:
        if old is not None:
            _delete_render_layer(rs, old)
            report["replaced"] = True
        rl = rs.createRenderLayer(layer_name)

        if black_others:
            col = rl.createCollection("%s_%s" % (layer_name, OTHERS))
            col.getSelector().setPattern("*")
            _ss, sg = _shader(OTHERS, palette.BACKGROUND)
            col.createOverride(col.name() + "_mat", typeIDs.materialOverride).setMaterial(sg)

        for layer in layers:
            info = infos[layer]
            if not info["shapes"]:
                report["empty"].append(layer)
                continue
            col = rl.createCollection("%s_%s" % (layer_name, safe(layer)))
            sel = col.getSelector()
            sel.setFilterType(selector.Filters.kShapes)
            sel.setStaticSelection(" ".join(info["shapes"]))
            _ss, sg = _shader(layer, info["color"])
            col.createOverride(col.name() + "_mat", typeIDs.materialOverride).setMaterial(sg)
            report["collections"].append((layer, col.name(), info["color"], len(info["shapes"])))

        if switch:
            rs.switchToLayer(rl)
    except Exception:
        failed = True
        raise
    finally:
        try:                                   # 選択を元に戻す（取り消しの 1 回にまとめるので chunk の中で）
            if selection:
                cmds.select(selection, replace=True)
            else:
                cmds.select(clear=True)
        except (RuntimeError, ValueError):
            pass
        cmds.undoInfo(closeChunk=True)
        if failed and cmds.undoInfo(query=True, state=True):
            try:                               # 途中で失敗したら、作る前の状態に戻す
                cmds.undo()
            except RuntimeError:
                pass
        _set_autokey(autokey)
    return report


def summary(report):
    """結果の 1 行（ステータス行用）。"""
    n = sum(c[3] for c in report["collections"])
    text = "レイヤー「%s」を%sました：コレクション %d 個（オブジェクト %d 個）" % (
        report["layer"], "作り直し" if report["replaced"] else "作り", len(report["collections"]), n)
    if report["empty"]:
        text += "。シーンに見つからないコレクション %d 個は飛ばしました" % len(report["empty"])
    return text
