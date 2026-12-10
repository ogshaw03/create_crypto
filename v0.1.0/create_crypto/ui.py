# -*- coding: utf-8 -*-
"""CREATE_CRYPTO のパネル（Maya の右にドッキング、幅 約 330px）。"""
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
ACCENT = "#f2c230"
ALL_NS = "（すべて）"
NO_NS = "（なし）"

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
class CryptoPanel(MayaQWidgetDockableMixin, QtWidgets.QWidget):

    def __init__(self, parent=None):
        super(CryptoPanel, self).__init__(parent=parent)
        self.setObjectName(OBJECT_NAME)
        self.setWindowTitle(TOOL_NAME)
        self.setStyleSheet(STYLE)
        self._infos = []
        self._checked = {}              # グループ -> チェック（読み込み直しても残す）
        self._rules = []
        self._filters = []
        self._jobs = []
        self._build()
        no_wheel(self, self._filters)
        self.refresh()
        self._start_jobs()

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

        # コレクション（ツールに入っている固定のルール）
        lay.addWidget(title("コレクション"))
        self.hint = QtWidgets.QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

        self.ns_row = QtWidgets.QWidget()
        ns_lay = QtWidgets.QHBoxLayout(self.ns_row)
        ns_lay.setContentsMargins(0, 0, 0, 0)
        ns_lay.addWidget(QtWidgets.QLabel("ネームスペース"))
        self.ns_combo = QtWidgets.QComboBox()
        self.ns_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.ns_combo.setMinimumContentsLength(6)
        self.ns_combo.setToolTip("リファレンスで読んだキャラクターが複数あるとき、どのネームスペースのキャラクターに色を当てるかを選びます。\n"
                                 "（すべて）= 全部のネームスペース、（なし）= ネームスペースのないもの（リグを直接開いたとき）だけ。\n"
                                 "同じキャラクターが 2 体いるときは、それぞれ別の色になります。")
        self.ns_combo.currentIndexChanged.connect(self._apply_ns_filter)
        ns_lay.addWidget(self.ns_combo, 1)
        lay.addWidget(self.ns_row)

        self.list = QtWidgets.QListWidget()
        self.list.setMinimumHeight(170)
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.list.itemChanged.connect(self._item_changed)
        lay.addWidget(self.list, 1)

        row = QtWidgets.QHBoxLayout()
        b_all = QtWidgets.QPushButton("すべて選ぶ")
        b_none = QtWidgets.QPushButton("すべて外す")
        b_reload = QtWidgets.QPushButton("読み込み直す")
        b_all.setToolTip("一覧に出ているコレクションを全部チェックします（シーンに見つからないものは除く）。")
        b_none.setToolTip("一覧に出ているコレクションのチェックを全部外します。")
        b_reload.setToolTip("シーンを読み直します。リファレンスを読み込んだあとなどに押してください。\n"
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
        self.name_edit.setToolTip("作るレンダーレイヤーの名前です（半角の英数字と _）。\n"
                                  "同じ名前のレイヤーがあるときは、作り直します。")
        self.name_edit.textChanged.connect(self._update_button)
        form.addRow("レイヤーの名前", self.name_edit)
        lay.addLayout(form)
        self.black_chk = QtWidgets.QCheckBox("ほかのオブジェクトを黒にする")
        self.black_chk.setChecked(True)
        self.black_chk.toggled.connect(self._update_button)
        self.black_chk.setToolTip("チェックしていないコレクションのものや、どのコレクションにも入っていないものを黒にします。\n"
                                  "外すと、それらは元のマテリアルのままです。")
        lay.addWidget(self.black_chk)
        self.switch_chk = QtWidgets.QCheckBox("作ったあと、このレイヤーに切り替える")
        self.switch_chk.setChecked(True)
        self.switch_chk.setToolTip("外すと、今のレンダーレイヤーのままにします。")
        lay.addWidget(self.switch_chk)
        lay.addStretch(0)

        self.build_btn = QtWidgets.QPushButton("クリプトのレイヤーを作る")
        self.build_btn.setObjectName("accent")
        self.build_btn.setToolTip("1 つのレンダーレイヤーの中に、チェックしたコレクションを作り、\n"
                                  "マテリアルオーバーライドで色のサーフェスシェーダーを当てます。Ctrl+Z 1 回で全部戻せます。")
        self.build_btn.clicked.connect(self.build)
        outer.addWidget(self.build_btn)

        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        fm = self.status.fontMetrics()
        self.status.setMinimumHeight(fm.lineSpacing() * 3 + 10)          # 3 行まで切れずに出す
        outer.addWidget(self.status)

    # -- 一覧 ---------------------------------------------------------------
    def refresh(self):
        """シーンを読み直す（ルールのキャラクターを探す）。"""
        error = ""
        try:
            self._rules = core.load_rules()
            self._infos = core.group_info(self._rules)
        except (palette.TooManyLayers, core.CryptoError, ValueError, OSError) as exc:
            self._rules, self._infos, error = getattr(self, "_rules", []), [], str(exc)
        chars = "、".join(r["character"] for r in self._rules) or "（なし）"
        self.hint.setText("キャラクター「%s」の決まったルールで色分けします。チェックしたコレクションに色を当てます。" % chars)
        current_ns = self.ns_combo.currentText()
        nss = core.namespaces(self._infos)
        self.ns_combo.blockSignals(True)
        self.ns_combo.clear()
        self.ns_combo.addItem(ALL_NS)
        for ns in nss:
            self.ns_combo.addItem(ns or NO_NS)
        i = self.ns_combo.findText(current_ns)
        self.ns_combo.setCurrentIndex(i if i >= 0 else 0)
        self.ns_combo.blockSignals(False)
        self.ns_row.setVisible(len(nss) > 1)

        self.list.blockSignals(True)
        self.list.clear()
        for info in self._infos:
            n = len(info["shapes"])
            text = "%s（%d）" % (info["layer"], n) if n else "%s（見つからない）" % info["layer"]
            it = QtWidgets.QListWidgetItem(swatch(info["color"]), text)
            it.setData(QtCore.Qt.UserRole, info["layer"])
            r, g, b = palette.hex_to_rgb(info["color"])
            tip = ["色 %s（R %.3f  G %.3f  B %.3f）" % (info["color"], r, g, b), "オブジェクト %d 個" % n]
            flags = QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
            if info["missing"]:
                tip.append("ルールにあってシーンに見つからないもの %d 個:\n  " % len(info["missing"])
                           + "\n  ".join(m.rsplit("|", 1)[-1] for m in info["missing"][:10]))
            if not n:
                flags = QtCore.Qt.ItemIsSelectable
                tip.append("シーンに見つからないので、コレクションは作りません。")
                checked = False
            else:
                checked = self._checked.get(info["layer"], True)
            it.setFlags(flags)
            it.setCheckState(QtCore.Qt.Checked if checked else QtCore.Qt.Unchecked)
            it.setToolTip("\n".join(tip))
            self.list.addItem(it)
        self.list.blockSignals(False)
        self._apply_ns_filter()
        if error:
            self.set_status(error)
        elif not self._infos:
            self.set_status("%s がシーンにいません。リグを読み込んでから［読み込み直す］を押してください。"
                            % "・".join(r["character"] for r in self._rules))
        else:
            n = len({(i["character"], i["namespace"]) for i in self._infos})
            self.set_status("キャラクター %d 体（コレクション %d 個）が見つかりました。" % (n, len(self._infos)))

    def _apply_ns_filter(self, *_):
        ns = self.ns_combo.currentText()
        for i in range(self.list.count()):
            it = self.list.item(i)
            layer = it.data(QtCore.Qt.UserRole)
            lay_ns = palette.namespace_of(layer)
            it.setHidden(not (ns == ALL_NS or (ns == NO_NS and not lay_ns) or ns == lay_ns))
        self._update_button()

    def _item_changed(self, it):
        self._checked[it.data(QtCore.Qt.UserRole)] = it.checkState() == QtCore.Qt.Checked
        self._update_button()

    def _set_all(self, on):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden() and it.flags() & QtCore.Qt.ItemIsUserCheckable:
                it.setCheckState(QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)

    def chosen_layers(self):
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden() and it.checkState() == QtCore.Qt.Checked:
                out.append(it.data(QtCore.Qt.UserRole))
        return out

    def _update_button(self, *_):
        name = self.name_edit.text().strip()
        try:
            exists = bool(name) and core.find_render_layer(name) is not None
        except core.CryptoError:
            exists = False
        n = len(self.chosen_layers())
        self.build_btn.setText(("クリプトのレイヤーを作り直す" if exists else "クリプトのレイヤーを作る")
                               + "（%d 個）" % n)
        self.build_btn.setEnabled(bool(self._infos) and (n > 0 or self.black_chk.isChecked()))

    # -- 作る ---------------------------------------------------------------
    def build(self):
        name = self.name_edit.text().strip()
        layers = self.chosen_layers()
        try:
            exists = core.find_render_layer(name) is not None if name else False
        except core.CryptoError as exc:
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, str(exc))
            return None
        if exists and QtWidgets.QMessageBox.question(
                self, TOOL_NAME, "レンダーレイヤー「%s」はもうあります。作り直しますか？\n"
                "（今のレイヤーの中身は消えます。Ctrl+Z で元に戻せます）" % name) != QtWidgets.QMessageBox.Yes:
            return None
        try:
            report = core.build(name, layers=layers, black_others=self.black_chk.isChecked(),
                                switch=self.switch_chk.isChecked(), replace=True)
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
        self.set_status(core.summary(report) + "。")
        print("[%s] %s" % (TOOL_NAME, core.summary(report)))
        self._update_button()
        return report

    def set_status(self, text):
        self.status.setText(text)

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
        for ev in ("SceneOpened", "NewSceneOpened"):
            try:
                self._jobs.append(cmds.scriptJob(event=[ev, self._on_scene]))
            except RuntimeError:
                pass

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
    """パネルを開く（開いていれば開き直す）。Maya の右にドッキングする。"""
    global _panel
    close()
    _panel = CryptoPanel()
    _panel.show(dockable=True, area="right", floating=False, width=WIDTH, retain=False)
    try:
        cmds.workspaceControl(WORKSPACE, edit=True, initialWidth=WIDTH, minimumWidth=False,
                              widthProperty="preferred")
    except RuntimeError:
        pass
    return _panel
