# -*- coding: utf-8 -*-
"""CREATE_CRYPTO のパネル（浮いたウィンドウで開く。ドラッグでドッキングもできる。幅 約 330px）。"""
from __future__ import annotations

import os
import traceback

import maya.cmds as cmds
import maya.OpenMayaUI as omui
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

try:                                   # Maya 2025+
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:                    # Maya 2023 / 2024
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

from . import __version__, TOOL_NAME
from . import core, palette

OBJECT_NAME = "CreateCryptoPanel"
WORKSPACE = OBJECT_NAME + "WorkspaceControl"
WIDTH = 330
HEIGHT = 780                            # 浮いたウィンドウで開くときの高さ
ACCENT = "#f2c230"

STYLE = """
QLabel#title { font-weight: bold; color: #dddddd; padding-top: 4px; }
QLabel#hint { color: #9a9a9a; }
QLabel#status { color: #bbbbbb; padding: 4px 2px; }
QPushButton { padding: 4px 8px; }
QPushButton#accent { background-color: %(a)s; color: #1e1e1e; font-weight: bold; border-radius: 3px; padding: 7px; }
QPushButton#accent:hover { background-color: #f7d35c; }
QPushButton#accent:disabled { background-color: #6b5f3a; color: #333333; }
QToolButton#menu { font-size: 15px; font-weight: bold; border: none; padding: 0px 6px; }
QToolButton#menu::menu-indicator { image: none; width: 0px; }
QListWidget::item { padding: 1px 2px; }
""" % {"a": ACCENT}


def maya_main_window():
    ptr = omui.MQtUtil.mainWindow()
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None


# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------
class _NoWheel(QtCore.QObject):
    """ホイールで値を変えさせない。ホイールはパネルのスクロールに渡す。"""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Wheel:
            p = obj.parent()
            while p is not None and not isinstance(p, QtWidgets.QAbstractScrollArea):
                p = p.parent()
            if p is not None:
                QtWidgets.QApplication.sendEvent(p.verticalScrollBar(), event)
            return True
        return False


def no_wheel(root, keep):
    f = _NoWheel(root)
    keep.append(f)
    for w in root.findChildren(QtWidgets.QComboBox) + root.findChildren(QtWidgets.QAbstractSpinBox):
        w.setFocusPolicy(QtCore.Qt.StrongFocus)
        w.installEventFilter(f)


def swatch(hex_color, size=14):
    pix = QtGui.QPixmap(size, size)
    pix.fill(QtGui.QColor(hex_color))
    p = QtGui.QPainter(pix)
    p.setPen(QtGui.QColor("#202020"))
    p.drawRect(0, 0, size - 1, size - 1)
    p.end()
    return QtGui.QIcon(pix)


def gradient_icon(size=14):
    """テクスチャ（マスクの画像）の印。"""
    pix = QtGui.QPixmap(size, size)
    p = QtGui.QPainter(pix)
    g = QtGui.QLinearGradient(0, 0, size, 0)
    g.setColorAt(0, QtGui.QColor("#000000"))
    g.setColorAt(1, QtGui.QColor("#ffffff"))
    p.fillRect(0, 0, size, size, g)
    p.setPen(QtGui.QColor("#202020"))
    p.drawRect(0, 0, size - 1, size - 1)
    p.end()
    return QtGui.QIcon(pix)


def breakable(text):
    """長いシーンの名前を '_' のあとで折り返せるようにする（折り返せないと、パネルの最小幅が広がる）。"""
    return text.replace("_", "_\u200b")


def title(text):
    lab = QtWidgets.QLabel(text)
    lab.setObjectName("title")
    return lab


# ---------------------------------------------------------------------------
# バージョン（インストーラーの画面）
# ---------------------------------------------------------------------------
def installer_path():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "install_create_crypto.py")


def load_installer():
    import importlib.util
    path = installer_path()
    if not os.path.isfile(path):
        raise RuntimeError("インストーラーが見つかりません: %s" % path)
    spec = importlib.util.spec_from_file_location("create_crypto_installer", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def open_versions_dialog():
    """「バージョン...」: インストーラーの「CREATE_CRYPTO のインストール」画面を開く。"""
    try:
        return load_installer().show_dialog()
    except Exception as exc:
        traceback.print_exc()
        QtWidgets.QMessageBox.warning(None, TOOL_NAME, "バージョンの切り替えの画面を開けませんでした:\n%s" % exc)
        return None


# ---------------------------------------------------------------------------
# パネル
# ---------------------------------------------------------------------------
_update_job = None


def check_new_version():
    """GitHub に新しい版があれば知らせる（インストーラーの check_for_update。1 日 1 回・開発版では見ない）。
    ないとき・失敗したときは何もしない。"""
    global _update_job
    if _update_job is not None and _update_job["thread"].is_alive():
        return
    try:
        _update_job = load_installer().check_for_update()
    except Exception:
        import logging
        logging.getLogger(__name__).debug("check_new_version", exc_info=True)


class CryptoPanel(MayaQWidgetDockableMixin, QtWidgets.QWidget):

    def __init__(self, parent=None):
        super(CryptoPanel, self).__init__(parent=parent)
        self.setObjectName(OBJECT_NAME)
        self.setWindowTitle(TOOL_NAME)
        self.setStyleSheet(STYLE)
        self._infos = []
        self._checked = {}              # グループ -> チェック（読み込み直しても残す）
        self._rules = []
        self._chars = []
        self._filters = []
        self._jobs = []
        self._build()
        no_wheel(self, self._filters)
        self.refresh()
        self._start_jobs()
        QtCore.QTimer.singleShot(2000, check_new_version)     # 新しいバージョンのお知らせ

    # -- 作り -------------------------------------------------------------
    def _build(self):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 6)
        outer.setSpacing(4)

        head = QtWidgets.QHBoxLayout()
        ver = QtWidgets.QLabel("v%s" % __version__)
        ver.setObjectName("hint")
        menu_btn = QtWidgets.QToolButton(text="⋮")
        menu_btn.setObjectName("menu")
        menu_btn.setToolTip("メニュー（色の一覧・バージョンの切り替えなど）")
        menu_btn.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(menu_btn)
        menu.addAction("色の一覧をコピー", self.copy_colors)
        menu.addSeparator()
        menu.addAction("バージョン...", self._versions)
        menu.addAction("%s について" % TOOL_NAME, self._about)
        menu_btn.setMenu(menu)
        self.main_menu = menu
        head.addWidget(ver)
        head.addStretch(1)
        head.addWidget(menu_btn)
        outer.addLayout(head)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        body = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)

        # キャラクターごとのコレクション（ツールに入っている固定のルール）
        lay.addWidget(title("キャラクター"))
        self.hint = QtWidgets.QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setMinimumHeight(190)
        self.tree.setIndentation(14)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.tree.setFocusPolicy(QtCore.Qt.NoFocus)
        self.tree.itemChanged.connect(self._item_changed)
        lay.addWidget(self.tree, 1)

        row = QtWidgets.QHBoxLayout()
        b_all = QtWidgets.QPushButton("すべて選ぶ")
        b_none = QtWidgets.QPushButton("すべて外す")
        b_reload = QtWidgets.QPushButton("読み込み直す")
        b_all.setToolTip("全部のキャラクターのコレクションをチェックします（シーンに見つからないものは除く）。")
        b_none.setToolTip("全部のキャラクターのコレクションのチェックを外します。")
        b_reload.setToolTip("シーンを読み直します。キャラクターをリファレンスで読み込んだあとに押してください。\n"
                            "（シーンを開き直したときは自動で読み直します）")
        b_all.clicked.connect(lambda: self._set_all(True))
        b_none.clicked.connect(lambda: self._set_all(False))
        b_reload.clicked.connect(self.refresh)
        for b in (b_all, b_none, b_reload):
            row.addWidget(b)
        lay.addLayout(row)

        # 作り方
        lay.addWidget(title("作り方"))
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.name_edit = QtWidgets.QLineEdit(core.DEFAULT_LAYER_NAME)
        self.name_edit.setToolTip("レンダーレイヤーの名前の頭です（半角の英数字と _）。\n"
                                  "キャラクターごとに「頭_シーンの名前」で作ります（例 crypto_SnowLeopard_Rig）。\n"
                                  "同じ名前のレイヤーがあるときは、作り直します。")
        self.name_edit.textChanged.connect(self._update_button)
        form.addRow("レイヤー名の頭", self.name_edit)
        lay.addLayout(form)
        self.black_chk = QtWidgets.QCheckBox("ほかのオブジェクトを黒にする")
        self.black_chk.setChecked(True)
        self.black_chk.toggled.connect(self._update_button)
        self.black_chk.setToolTip("チェックしていないコレクションのものや、ほかのキャラクター・背景などを黒にします。\n"
                                  "外すと、それらは元のマテリアルのままです。")
        lay.addWidget(self.black_chk)
        self.switch_chk = QtWidgets.QCheckBox("作ったあと、そのレイヤーに切り替える")
        self.switch_chk.setChecked(True)
        self.switch_chk.setToolTip("2 体以上作ったときは、最初のキャラクターのレイヤーに切り替えます。\n"
                                   "外すと、今のレンダーレイヤーのままにします。")
        lay.addWidget(self.switch_chk)

        # 作ったレイヤー
        lay.addWidget(title("作ったレイヤー"))
        self.layer_list = QtWidgets.QListWidget()
        self.layer_list.setMinimumHeight(110)
        self.layer_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.layer_list.setToolTip("このツールで作ったレンダーレイヤーです。ダブルクリックで表示します。")
        self.layer_list.itemDoubleClicked.connect(lambda _it: self.show_selected_layer())
        self.layer_list.itemSelectionChanged.connect(self._update_layer_buttons)
        lay.addWidget(self.layer_list)
        lrow = QtWidgets.QHBoxLayout()
        self.b_show = QtWidgets.QPushButton("表示する")
        self.b_master = QtWidgets.QPushButton("元に戻す")
        self.b_delete = QtWidgets.QPushButton("削除")
        self.b_show.setToolTip("選んだレイヤーに切り替えます。")
        self.b_master.setToolTip("元のレイヤー（masterLayer）に切り替えます。")
        self.b_delete.setToolTip("選んだレイヤーを削除します（確認が出ます。Ctrl+Z で戻せます）。")
        self.b_show.clicked.connect(self.show_selected_layer)
        self.b_master.clicked.connect(self.show_master)
        self.b_delete.clicked.connect(self.delete_selected_layers)
        for b in (self.b_show, self.b_master, self.b_delete):
            lrow.addWidget(b)
        lay.addLayout(lrow)

        self.build_btn = QtWidgets.QPushButton("レイヤーを作る")
        self.build_btn.setObjectName("accent")
        self.build_btn.setToolTip("チェックしたキャラクターごとに、レンダーレイヤーを 1 つずつ作ります（アウトライナで選ぶ必要はありません）。\n"
                                  "チェックしたコレクションに、マテリアルオーバーライドで色のサーフェスシェーダーを当てます。\n"
                                  "キャラクターの行のチェックを外すと、そのキャラクターのレイヤーは作りません。\n"
                                  "Ctrl+Z 1 回で全部戻せます。")
        self.build_btn.clicked.connect(self.build)
        outer.addWidget(self.build_btn)

        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        fm = self.status.fontMetrics()
        self.status.setMinimumHeight(fm.lineSpacing() * 3 + 10)          # 3 行まで切れずに出す
        outer.addWidget(self.status)

    # -- キャラクターの一覧 ---------------------------------------------------
    def refresh(self):
        """シーンを読み直す（ルールのキャラクターを探す）。"""
        error, relink = "", dict(fixed=[], missing=[])
        try:
            self._rules = core.load_rules()
            self._infos = core.group_info(self._rules)
            relink = core.relink_textures()          # 別のパソコンで作ったレイヤーの画像を、このパソコンのツールに
        except (palette.TooManyLayers, core.CryptoError, ValueError, OSError) as exc:
            self._rules, self._infos, error = getattr(self, "_rules", []), [], str(exc)
        self._chars = core.characters(self._infos)
        self.hint.setText("シーンのキャラクターを自動で見つけます。チェックしたキャラクターごとにレイヤーを作り、"
                          "チェックしたコレクションに色を当てます。")

        self.tree.blockSignals(True)
        self.tree.clear()
        tristate = getattr(QtCore.Qt, "ItemIsAutoTristate", None) or QtCore.Qt.ItemIsTristate
        bold = QtGui.QFont(self.tree.font())
        bold.setBold(True)
        for ch in self._chars:
            top = QtWidgets.QTreeWidgetItem([ch["label"]])
            top.setData(0, QtCore.Qt.UserRole, ("char", ch["root"]))
            top.setFont(0, bold)
            top.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable | tristate)
            top.setToolTip(0, "%s（ルール: %s）\nシーン: %s\n%s" % (
                ch["label"], ch["character"], ch["scene"] or "リファレンスではありません（ルールの名前で出しています）", ch["root"]))
            self.tree.addTopLevelItem(top)
            for info in ch["groups"]:
                n = len(info["shapes"])
                text = "%s（%d）" % (info["base"], n) if n else "%s（見つからない）" % info["base"]
                it = QtWidgets.QTreeWidgetItem([text])
                it.setIcon(0, swatch(info["color"]))
                it.setData(0, QtCore.Qt.UserRole, ("group", info["layer"]))
                r, g, b = palette.hex_to_rgb(info["color"])
                tip = ["色 %s（R %.3f  G %.3f  B %.3f）" % (info["color"], r, g, b), "オブジェクト %d 個" % n]
                if info["missing"]:
                    tip.append("ルールにあってシーンに見つからないもの %d 個:\n  " % len(info["missing"])
                               + "\n  ".join(m.rsplit("|", 1)[-1] for m in info["missing"][:10]))
                if not n:
                    it.setFlags(QtCore.Qt.NoItemFlags)
                    tip.append("シーンに見つからないので、コレクションは作りません。")
                    it.setCheckState(0, QtCore.Qt.Unchecked)
                else:
                    it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
                    on = self._checked.get(info["layer"], True)
                    it.setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
                it.setToolTip(0, "\n".join(tip))
                top.addChild(it)
                for t in info.get("textures", []):          # テクスチャで分けるクリプト（別のレイヤー）
                    tt = QtWidgets.QTreeWidgetItem(["%s（別レイヤー・画像のまま%s）" % (t["name"], "・仮" if t["placeholder"] else "")])
                    tt.setIcon(0, gradient_icon())
                    tt.setData(0, QtCore.Qt.UserRole, ("texture", t["layer"]))
                    tip = ["グラデーションがあるので、色のクリプトには混ぜず、別のレンダーレイヤー（〜_%s）に" % t["name"],
                           "モデラーのマスクの画像（チーク・白目など）をそのまま出します（ほかのものは黒。手前にあるものには隠れます）。",
                           "色のレイヤーでは %s は %s の色のままです。" % (t["name"], info["base"]),
                           "貼るオブジェクト %d 個: %s" % (len(t["shapes"]), "、".join(x.rsplit("|", 1)[-1] for x in t["shapes"]) or "なし"),
                           "テクスチャ: %s" % t["file"],
                           "（画像はツールに入っています。別のパソコンで開いても、そのパソコンのツールの画像につなぎ直します）"]
                    if t["placeholder"]:
                        tip.append("いまは仮の画像です（モデラーの画像に差し替えます）。")
                    if not t["exists"]:
                        tip.append("この画像がツールにありません。ツールを入れ直してください。")
                    if t["shapes"] and t["exists"]:
                        tt.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
                        tt.setCheckState(0, QtCore.Qt.Checked if self._checked.get(t["layer"], True) else QtCore.Qt.Unchecked)
                    else:
                        tt.setFlags(QtCore.Qt.NoItemFlags)
                        if not t["shapes"]:
                            tip.append("シーンに見つからないので、作りません。")
                    tt.setToolTip(0, "\n".join(tip))
                    it.addChild(tt)
                it.setExpanded(True)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self.refresh_layers()
        self._update_button()
        if error:
            self.set_status(error)
        elif not self._infos:
            self.set_status("%s がシーンにいません。リグを読み込んでから［読み込み直す］を押してください。"
                            % "・".join(r["character"] for r in self._rules))
        else:
            text = "キャラクター %d 体が見つかりました：%s" % (len(self._chars), "、".join(c["label"] for c in self._chars))
            if relink["missing"]:
                text += "。テクスチャの画像がツールにありません（ツールを入れ直してください）：%s" % "、".join(relink["missing"])
            elif relink["fixed"]:
                text += "。テクスチャ %d 個を、このパソコンのツールの画像につなぎ直しました" % len(relink["fixed"])
            self.set_status(text)

    def _items(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            yield top
            for j in range(top.childCount()):
                yield top.child(j)
                for k in range(top.child(j).childCount()):
                    yield top.child(j).child(k)

    def _item_changed(self, it, _col=0):
        kind, key = it.data(0, QtCore.Qt.UserRole)
        if kind in ("group", "texture"):
            self._checked[key] = it.checkState(0) == QtCore.Qt.Checked
        else:                                   # キャラクターの行：子の状態を覚える
            for j in range(it.childCount()):
                c = it.child(j)
                if c.flags() & QtCore.Qt.ItemIsUserCheckable:
                    self._checked[c.data(0, QtCore.Qt.UserRole)[1]] = c.checkState(0) == QtCore.Qt.Checked
        self._update_button()

    def _set_all(self, on):
        for it in self._items():
            if it.data(0, QtCore.Qt.UserRole)[0] in ("group", "texture") and it.flags() & QtCore.Qt.ItemIsUserCheckable:
                it.setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)

    def chosen_layers(self):
        """チェックしたグループ（全部のキャラクター）。"""
        return [it.data(0, QtCore.Qt.UserRole)[1] for it in self._items()
                if it.data(0, QtCore.Qt.UserRole)[0] == "group" and it.checkState(0) == QtCore.Qt.Checked]

    def chosen_textures(self):
        """チェックしたテクスチャ（別のレイヤーで出すもの）。"""
        return [it.data(0, QtCore.Qt.UserRole)[1] for it in self._items()
                if it.data(0, QtCore.Qt.UserRole)[0] == "texture" and it.checkState(0) == QtCore.Qt.Checked]

    def _targets(self):
        """作るキャラクター（コレクションを 1 つ以上チェックしたもの。一覧の順）と、レイヤーの名前。
        [(キャラクター, レイヤー名)]。"""
        prefix = self.name_edit.text().strip()
        chars = {c["root"]: c for c in self._chars}
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            root = top.data(0, QtCore.Qt.UserRole)[1]
            if root in chars and top.checkState(0) != QtCore.Qt.Unchecked:
                out.append((chars[root], core.layer_name_for(prefix, chars[root])))
        return out

    def _update_button(self, *_):
        targets = self._targets()
        try:
            exists = any(core.find_render_layer(n) is not None for _c, n in targets)
        except core.CryptoError:
            exists = False
        if not self._chars:
            text = "キャラクターがいません"
        elif not targets:
            text = "作るキャラにチェックを付けてください"
        else:
            verb = "レイヤーを作り直す" if exists else "レイヤーを作る"
            text = "%s（%s）" % (verb, "・".join(c["label"] for c, _n in targets))
            if self.build_btn.fontMetrics().horizontalAdvance(text) > WIDTH - 60:     # 長いときは数だけ
                text = "%s（%d 体）" % (verb, len(targets))
        self.build_btn.setText(text)
        self.build_btn.setEnabled(bool(targets))

    # -- 作る ---------------------------------------------------------------
    def build(self):
        targets = self._targets()
        if not targets:
            self.set_status("作るキャラクターのコレクションにチェックを付けてください。")
            return None
        try:
            existing = [n for _c, n in targets if core.find_render_layer(n) is not None]
        except core.CryptoError as exc:
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, str(exc))
            return None
        if existing and QtWidgets.QMessageBox.question(
                self, TOOL_NAME, "レンダーレイヤー「%s」はもうあります。作り直しますか？\n"
                "（今のレイヤーの中身は消えます。Ctrl+Z で元に戻せます）" % "」「".join(existing)) != QtWidgets.QMessageBox.Yes:
            return None
        try:
            reports = core.build_characters([c["root"] for c, _n in targets], prefix=self.name_edit.text().strip(),
                                            layers=self.chosen_layers(), black_others=self.black_chk.isChecked(),
                                            switch=self.switch_chk.isChecked(), rules=self._rules,
                                            textures=self.chosen_textures())
        except core.CryptoError as exc:
            self.set_status("作れませんでした。")
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, str(exc))
            return None
        except Exception as exc:
            traceback.print_exc()
            self.set_status("作れませんでした。")
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, "レイヤーを作れませんでした。シーンは作る前の状態に戻しました。\n"
                                          "くわしくはスクリプトエディタを見てください。\n\n%s" % exc)
            return None
        for r in reports:
            print("[%s] %s" % (TOOL_NAME, core.summary(r)))
        if len(reports) == 1:
            self.set_status(core.summary(reports[0]) + "。")
        else:
            n_tex = sum(1 for r in reports if r.get("texture"))
            self.set_status("レイヤー %d 個（%s）を作りました：コレクション %d 個%s。" % (
                len(reports), "・".join(r["layer"] for r in reports),
                sum(len(r["collections"]) for r in reports if not r.get("texture")),
                "・テクスチャ %d 個" % n_tex if n_tex else ""))
        self.refresh_layers()
        self._update_button()
        return reports

    # -- 作ったレイヤー ---------------------------------------------------------
    def refresh_layers(self):
        try:
            layers = core.crypto_layers()
        except core.CryptoError:
            layers = []
        keep = {it.data(QtCore.Qt.UserRole) for it in self.layer_list.selectedItems()}
        self.layer_list.clear()
        for l in layers:
            what = "テクスチャ %s（画像のまま）" % l["texture"] if l["texture"] else "コレクション %d" % l["collections"]
            text = "%s\n　%s%s" % (l["name"], what, "（表示中）" if l["visible"] else "")
            it = QtWidgets.QListWidgetItem(text)
            it.setData(QtCore.Qt.UserRole, l["name"])
            it.setToolTip("レンダーレイヤー %s\nキャラクター: %s\nコレクション %d 個" % (l["name"], l["characters"], l["collections"]))
            if l["visible"]:
                f = QtGui.QFont(self.layer_list.font())
                f.setBold(True)
                it.setFont(f)
            self.layer_list.addItem(it)
            it.setSelected(l["name"] in keep)
        self._update_layer_buttons()

    def _selected_layer_names(self):
        return [it.data(QtCore.Qt.UserRole) for it in self.layer_list.selectedItems()]

    def _update_layer_buttons(self):
        names = self._selected_layer_names()
        self.b_show.setEnabled(len(names) == 1)
        self.b_delete.setEnabled(bool(names))
        self.b_master.setEnabled(self.layer_list.count() > 0)

    def show_selected_layer(self):
        names = self._selected_layer_names()
        if len(names) != 1:
            return
        try:
            core.show_layer(names[0])
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, "切り替えられませんでした:\n%s" % exc)
            return
        self.set_status("レイヤー「%s」に切り替えました。" % names[0])
        self.refresh_layers()

    def show_master(self):
        try:
            core.show_layer(None)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, "切り替えられませんでした:\n%s" % exc)
            return
        self.set_status("元のレイヤー（masterLayer）に切り替えました。")
        self.refresh_layers()

    def delete_selected_layers(self):
        names = self._selected_layer_names()
        if not names:
            return
        if QtWidgets.QMessageBox.question(
                self, TOOL_NAME, "レンダーレイヤー「%s」を削除しますか？\n（Ctrl+Z で元に戻せます）"
                % "」「".join(names)) != QtWidgets.QMessageBox.Yes:
            return
        try:
            n = core.delete_layers(names)
        except Exception as exc:
            traceback.print_exc()
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, "削除できませんでした:\n%s" % exc)
            return
        self.set_status("レイヤー %d 個を削除しました（%s）。" % (n, "・".join(names)))
        self.refresh_layers()
        self._update_button()

    def set_status(self, text):
        self.status.setText(breakable(text))

    def copy_colors(self):
        QtWidgets.QApplication.clipboard().setText(core.color_table(self._infos))
        self.set_status("色の一覧をクリップボードにコピーしました（%d 個）。" % len(self._infos))

    # -- メニュー ------------------------------------------------------------
    def _versions(self):
        """インストーラーの画面は、メニューの処理が終わってから開く（インストールでパネルを閉じて開き直すため）。"""
        import maya.utils
        maya.utils.executeDeferred(open_versions_dialog)

    def _about(self):
        QtWidgets.QMessageBox.about(
            self, TOOL_NAME,
            "%s %s\n\nキャラクターごとの決まったルールで、コレクションごとに決まった色のサーフェスシェーダーを当てた、"
            "クリプトマットのようなレンダーレイヤーを作ります。ほかのシーンで実行しても同じ色になります。\n\n"
            "ルール: %s" % (TOOL_NAME, __version__, "、".join(r["character"] for r in getattr(self, "_rules", []))))

    # -- シーンが変わったとき -------------------------------------------------
    def _start_jobs(self):
        for ev, fn in (("SceneOpened", self._on_scene), ("NewSceneOpened", self._on_scene),
                       ("renderLayerManagerChange", self._on_layers_job)):
            try:
                self._jobs.append(cmds.scriptJob(event=[ev, fn]))
            except RuntimeError:
                pass

    def _on_layers_job(self):
        try:
            self.refresh_layers()
            self._update_button()           # 作る / 作り直す
        except RuntimeError:
            self._kill_jobs()

    def _kill_jobs(self):
        for j in self._jobs:
            try:
                if cmds.scriptJob(exists=j):
                    cmds.scriptJob(kill=j, force=True)
            except RuntimeError:
                pass
        self._jobs = []

    def _on_scene(self):
        try:
            self.refresh()
        except RuntimeError:                # パネルがもう消えている
            self._kill_jobs()

    def closeEvent(self, event):
        self._kill_jobs()
        super(CryptoPanel, self).closeEvent(event)

    def dockCloseEventTriggered(self):
        self._kill_jobs()


_panel = None


def close():
    global _panel
    if _panel is not None:
        try:
            _panel._kill_jobs()
        except RuntimeError:
            pass
    if cmds.workspaceControl(WORKSPACE, exists=True):
        cmds.deleteUI(WORKSPACE)
    _panel = None


def show():
    """パネルを開く（開いていれば開き直す）。ドッキングせず、浮いたウィンドウで開く（利用者がドラッグすればドッキングできる）。"""
    global _panel
    close()
    _panel = _open()
    if not cmds.workspaceControl(WORKSPACE, query=True, floating=True):
        # Maya は名前ごとに前の状態を覚えていて、floating=True よりそちらを優先する。前がドッキングなら、覚えている状態を
        # 消して開き直す（前も浮いていたときは消さない。利用者が置いた場所と大きさで開く）。
        close()
        if cmds.workspaceControlState(WORKSPACE, exists=True):
            cmds.workspaceControlState(WORKSPACE, remove=True)
        _panel = _open()
    return _panel


def _open():
    panel = CryptoPanel()
    panel.show(dockable=True, floating=True, width=WIDTH, height=HEIGHT, retain=False)
    try:
        cmds.workspaceControl(WORKSPACE, edit=True, initialWidth=WIDTH, minimumWidth=False,
                              widthProperty="preferred")
    except RuntimeError:
        pass
    return panel
