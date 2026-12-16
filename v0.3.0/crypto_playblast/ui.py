# -*- coding: utf-8 -*-
"""CRYPTO_PLAYBLAST のパネル（浮いたウィンドウ、幅 約 330px。ドッキングもできる）。見た目と部品は create_crypto と同じものを使う。"""
from __future__ import annotations

import os
import traceback

import maya.cmds as cmds
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

try:                                   # Maya 2025+
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:                    # Maya 2023 / 2024
    from PySide2 import QtCore, QtGui, QtWidgets

from create_crypto import ui as common

from . import __version__, TOOL_NAME
from . import core, files

OBJECT_NAME = "CryptoPlayblastPanel"
WORKSPACE = OBJECT_NAME + "WorkspaceControl"
WIDTH = 330
HEIGHT = 760
OPTION = "cryptoPlayblast_"             # optionVar の名前の頭（前に使った設定を覚える）
STEP_MS = 60                            # 1 段ごとに画面を更新し、［中止］を受け付ける

FRAME_MODES = [("レンダー設定の範囲", core.FRAMES_RENDER), ("タイムスライダーの範囲", core.FRAMES_TIMELINE)]


def _load(name, default):
    return cmds.optionVar(query=OPTION + name) if cmds.optionVar(exists=OPTION + name) else default


def _save(name, value):
    if isinstance(value, bool) or isinstance(value, int):
        cmds.optionVar(intValue=(OPTION + name, int(value)))
    else:
        cmds.optionVar(stringValue=(OPTION + name, value))


class PlayblastPanel(MayaQWidgetDockableMixin, QtWidgets.QWidget):

    def __init__(self, parent=None):
        super(PlayblastPanel, self).__init__(parent=parent)
        self.setObjectName(OBJECT_NAME)
        self.setWindowTitle(TOOL_NAME)
        self.setStyleSheet(common.STYLE)
        self.setMinimumWidth(260)       # これより細いと、ボタンの文字が切れる
        self._filters = []
        self._run = None                # 書き出し中の generator
        self._jobs = []                 # 書き出すシーン
        self._results = {}              # シーン -> (状態, 文字)
        self._cancel = False
        self._build()
        common.no_wheel(self, self._filters)
        self.refresh()

    # -- 作り -------------------------------------------------------------
    def _path_row(self, lay, name, tip, browse):
        row = QtWidgets.QHBoxLayout()
        edit = QtWidgets.QLineEdit(_load(name, ""))
        edit.setPlaceholderText("フォルダを選んでください")
        edit.setToolTip(tip)
        b = QtWidgets.QPushButton("選ぶ...")
        b.clicked.connect(browse)
        row.addWidget(edit, 1)
        row.addWidget(b)
        lay.addLayout(row)
        return edit, b

    def _build(self):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 6)
        outer.setSpacing(4)

        head = QtWidgets.QHBoxLayout()
        ver = QtWidgets.QLabel("v%s" % __version__)
        ver.setObjectName("hint")
        menu_btn = QtWidgets.QToolButton(text="⋮")
        menu_btn.setObjectName("menu")
        menu_btn.setToolTip("メニュー（バージョンの切り替えなど）")
        menu_btn.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(menu_btn)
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
        self.body = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.scroll.setWidget(self.body)
        outer.addWidget(self.scroll, 1)

        # シーン
        lay.addWidget(common.title("シーンのフォルダ"))
        self.scene_edit, _b = self._path_row(
            lay, "scenes", "このフォルダの中のシーン（.ma / .mb）を順に開いて書き出します。サブフォルダの中は見ません。\n"
            "シーンは開くだけで、保存はしません。", self._browse_scenes)
        self.scene_edit.editingFinished.connect(self._scenes_changed)
        self.scene_list = QtWidgets.QListWidget()
        self.scene_list.setMinimumHeight(170)
        self.scene_list.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.scene_list.setFocusPolicy(QtCore.Qt.NoFocus)
        self.scene_list.setWordWrap(True)
        self.scene_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.scene_list.itemChanged.connect(lambda _it: self._update_button())
        lay.addWidget(self.scene_list, 1)
        row = QtWidgets.QHBoxLayout()
        for text, tip, fn in (("すべて選ぶ", "全部のシーンをチェックします。", lambda: self._set_all(True)),
                              ("すべて外す", "全部のシーンのチェックを外します。", lambda: self._set_all(False)),
                              ("読み込み直す", "フォルダの中を読み直します。", self.refresh)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, f=fn: f())
            row.addWidget(b)
        lay.addLayout(row)

        # 書き出し先
        lay.addWidget(common.title("書き出し先"))
        self.out_edit, _b = self._path_row(
            lay, "output", "この中にシーン名のフォルダを作り、その中にレイヤーごとの連番 PNG を書き出します。\n"
            "<書き出し先>/<シーン名>/<レイヤー名>/<レイヤー名>.0001.png", self._browse_output)
        self.out_edit.textChanged.connect(self._update_button)
        self.out_hint = QtWidgets.QLabel("シーン名のフォルダを作り、その中にレイヤーごとの連番 PNG を書き出します。")
        self.out_hint.setObjectName("hint")
        self.out_hint.setWordWrap(True)
        lay.addWidget(self.out_hint)

        # 書き出し方
        lay.addWidget(common.title("書き出し方"))
        self.keep_chk = QtWidgets.QCheckBox("もうあるクリプトは作り直さない")
        self.keep_chk.setToolTip("オン：シーンにもうクリプトのレイヤーがあるキャラクターは、作るのをスキップして、そのレイヤーを書き出します。\n"
                                 "オフ：もうあっても、今のルールで作り直してから書き出します（シーンのファイルは変わりません）。\n"
                                 "クリプトのレイヤーがないキャラクターは、どちらでも CREATE_CRYPTO で作ります。")
        lay.addWidget(self.keep_chk)
        self.aa_chk = QtWidgets.QCheckBox("輪郭をなめらかにする")
        self.aa_chk.setToolTip("オフ：どのピクセルも決まった色のどれかになります（色で正確に抜けます。輪郭はギザギザ）。\n"
                               "オン：輪郭に、となりの色と混ざった中間の色が入ります。")
        lay.addWidget(self.aa_chk)
        self.dg_chk = QtWidgets.QCheckBox("書き出し中だけ評価モードを DG にする")
        self.dg_chk.setToolTip("パラレル評価でリグの動きが崩れるシーンで使います。終わったら元の評価モードに戻します。")
        lay.addWidget(self.dg_chk)
        for chk, name, default in ((self.keep_chk, "keep", 1), (self.aa_chk, "antialias", 0), (self.dg_chk, "dg", 0)):
            chk.setChecked(bool(_load(name, default)))
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.frames_combo = QtWidgets.QComboBox()
        for text, mode in FRAME_MODES:
            self.frames_combo.addItem(text, mode)
        self.frames_combo.setCurrentIndex(max(0, self.frames_combo.findData(_load("frames", core.FRAMES_RENDER))))
        self.frames_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.frames_combo.setMinimumContentsLength(6)
        self.frames_combo.setToolTip("書き出すフレームの範囲です。シーンごとの設定を使います。\n"
                                     "レンダー設定が 1 フレームだけ（Single Frame）のシーンは、タイムスライダーの範囲で書き出します。\n"
                                     "解像度はレンダー設定のものです。")
        form.addRow("フレーム", self.frames_combo)
        self.camera_edit = QtWidgets.QLineEdit(_load("camera", ""))
        self.camera_edit.setPlaceholderText("空ならレンダー設定のカメラ")
        self.camera_edit.setToolTip("書き出すカメラの名前です。* が使えます（例 shot*_cam）。ネームスペースは省けます。\n"
                                    "空のとき：レンダー設定のカメラ。それが persp のままでも、ほかにカメラが 1 つだけあれば、そのカメラ。\n"
                                    "カメラが 2 つ以上になるときは、カメラごとにフォルダを分けます。")
        form.addRow("カメラ", self.camera_edit)
        lay.addLayout(form)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(8)
        self.progress.hide()
        outer.addWidget(self.progress)
        bottom = QtWidgets.QHBoxLayout()
        self.run_btn = QtWidgets.QPushButton("書き出す")
        self.run_btn.setObjectName("accent")
        self.run_btn.setToolTip("チェックしたシーンを順に開き、クリプトのレイヤーを用意して、プレイブラストで書き出します。\n"
                                "シーンは保存しません。終わったら、Maya は新しい空のシーンになります。")
        self.run_btn.clicked.connect(self._run_clicked)
        self.open_btn = QtWidgets.QPushButton("開く")
        self.open_btn.setToolTip("書き出し先のフォルダをエクスプローラーで開きます。")
        self.open_btn.clicked.connect(self._open_output)
        bottom.addWidget(self.run_btn, 1)
        bottom.addWidget(self.open_btn)
        outer.addLayout(bottom)

        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        self.status.setMinimumHeight(self.status.fontMetrics().lineSpacing() * 3 + 10)
        outer.addWidget(self.status)

    # -- フォルダ -----------------------------------------------------------
    def _browse(self, edit, text):
        got = QtWidgets.QFileDialog.getExistingDirectory(self, text, edit.text().strip())
        if got:
            edit.setText(got.replace("\\", "/"))
        return bool(got)

    def _browse_scenes(self):
        if self._browse(self.scene_edit, "シーンのフォルダ"):
            self._scenes_changed()

    def _browse_output(self):
        if self._browse(self.out_edit, "書き出し先"):
            self._update_button()

    def _scenes_changed(self):
        folder = self.scene_edit.text().strip()
        if folder != getattr(self, "_folder", None):
            self._results = {}
            self.refresh()

    def _open_output(self):
        folder = self.out_edit.text().strip()
        if not os.path.isdir(folder):
            self.set_status("書き出し先のフォルダがまだありません。")
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))

    # -- シーンの一覧 ---------------------------------------------------------
    def refresh(self):
        if self._run is not None:
            return
        self._folder = self.scene_edit.text().strip()
        off = {it.data(QtCore.Qt.UserRole) for it in self._items() if it.checkState() != QtCore.Qt.Checked}
        scenes = files.find_scenes(self._folder)
        self.scene_list.blockSignals(True)
        self.scene_list.clear()
        for path in scenes:
            it = QtWidgets.QListWidgetItem()
            it.setData(QtCore.Qt.UserRole, path)
            it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.Unchecked if path in off else QtCore.Qt.Checked)
            self.scene_list.addItem(it)
            self._show_item(it)
        self.scene_list.blockSignals(False)
        self._update_button()
        if not self._folder:
            self.set_status("シーンのフォルダと、書き出し先を選んでください。")
        elif not os.path.isdir(self._folder):
            self.set_status("シーンのフォルダがありません。")
        else:
            self.set_status("シーンが %d 個見つかりました。" % len(scenes) if scenes else
                            "このフォルダにシーン（.ma / .mb）がありません。")

    def _items(self):
        return [self.scene_list.item(i) for i in range(self.scene_list.count())]

    def _show_item(self, it):
        path = it.data(QtCore.Qt.UserRole)
        state, text = self._results.get(path, ("", ""))
        mark = {"done": "✓ ", "error": "× ", "work": "▶ "}.get(state, "")
        name = os.path.basename(path)
        self.scene_list.blockSignals(True)
        it.setText(common.breakable(name + ("\n" + mark + text if text else "")))
        it.setToolTip(path + ("\n" + text if text else ""))
        it.setForeground(QtGui.QBrush(QtGui.QColor("#ff8a7a")) if state == "error" else QtGui.QBrush())
        self.scene_list.blockSignals(False)

    def _set_all(self, on):
        for it in self._items():
            it.setCheckState(QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)

    def checked(self):
        return [it.data(QtCore.Qt.UserRole) for it in self._items() if it.checkState() == QtCore.Qt.Checked]

    def _update_button(self, *_):
        if self._run is not None:
            return
        n = len(self.checked())
        out = self.out_edit.text().strip()
        if not self.scene_list.count():
            text = "シーンのフォルダを選んでください"
        elif not n:
            text = "シーンにチェックを付けてください"
        elif not out:
            text = "書き出し先を選んでください"
        else:
            text = "書き出す（%d シーン）" % n
        self.run_btn.setText(text)
        self.run_btn.setEnabled(bool(n and out))

    def options(self):
        return core.Options(self.out_edit.text().strip().replace("\\", "/"), keep_existing=self.keep_chk.isChecked(),
                            frames=self.frames_combo.currentData(), camera=self.camera_edit.text(),
                            antialias=self.aa_chk.isChecked(), dg=self.dg_chk.isChecked())

    def _remember(self):
        _save("scenes", self.scene_edit.text().strip())
        _save("output", self.out_edit.text().strip())
        _save("keep", self.keep_chk.isChecked())
        _save("antialias", self.aa_chk.isChecked())
        _save("dg", self.dg_chk.isChecked())
        _save("frames", self.frames_combo.currentData())
        _save("camera", self.camera_edit.text().strip())

    # -- 書き出し -------------------------------------------------------------
    def _run_clicked(self):
        if self._run is not None:
            self._cancel = True
            self.run_btn.setEnabled(False)
            self.run_btn.setText("中止しています...")
            return
        self.start()

    def _ask(self, text, go):
        """確認。go は進むほうのボタンの言葉（Enter・Esc は「やめる」）。"""
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, TOOL_NAME, text, parent=self)
        yes = box.addButton(go, QtWidgets.QMessageBox.AcceptRole)
        no = box.addButton("やめる", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        (getattr(box, "exec", None) or box.exec_)()
        return box.clickedButton() is yes

    def start(self):
        scenes, opt = self.checked(), self.options()
        if not scenes or not opt.output:
            return
        try:
            core.check_create_crypto()
            os.makedirs(opt.output, exist_ok=True)
        except (core.PlayblastError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, TOOL_NAME, "書き出しを始められません:\n%s" % exc)
            return
        names = files.folder_names(files.find_scenes(self._folder))
        old = [names[p] for p in scenes if p in names and files.has_output(os.path.join(opt.output, names[p]))]
        if old and not self._ask("%d シーンは、もう書き出した素材があります（%s%s）。\n上書きしますか？" % (
                len(old), "、".join(old[:3]), " など" if len(old) > 3 else ""), "上書きする"):
            return
        if core.has_unsaved_work() and not self._ask(
                "いま開いているシーンに、保存していない変更があります。\n書き出しを始めると、この変更は失われます。続けますか？", "保存せずに続ける"):
            return
        self._remember()
        self._results = {}
        for it in self._items():
            self._show_item(it)
        self._jobs, self._cancel = scenes, False
        self._counts = {"done": 0, "error": 0}
        self.body.setEnabled(False)
        self.progress.setRange(0, len(scenes))
        self.progress.setValue(0)
        self.progress.show()
        self.run_btn.setText("中止する")
        self.run_btn.setToolTip("いま書き出しているレイヤーが終わったところで止めます。")
        self._run = core.run(scenes, opt)
        QtCore.QTimer.singleShot(STEP_MS, self._step)

    def _step(self):
        run = self._run
        if run is None:
            return
        try:
            if self._cancel:
                self._finish()
                return
            i, state, text, result = next(run)
            if self._run is None:           # 書き出しているあいだにパネルが閉じられた
                run.close()
                return
        except StopIteration:
            self._finish()
            return
        except Exception as exc:
            traceback.print_exc()
            self._finish("書き出しを続けられませんでした: %s" % exc)
            return
        path = self._jobs[i]
        self._results[path] = (state, text)
        if result and result["notes"]:
            self._results[path] = (state, text + "\n" + "\n".join("注意：" + n for n in result["notes"]))
        for it in self._items():
            if it.data(QtCore.Qt.UserRole) == path:
                self._show_item(it)
                self.scene_list.scrollToItem(it)
        if state == "work":
            self.set_status("%d/%d %s：%s" % (i + 1, len(self._jobs), os.path.basename(path), text))
        else:
            self._counts[state] += 1
            self.progress.setValue(i + 1)
            print("[%s] %s: %s" % (TOOL_NAME, os.path.basename(path), self._results[path][1].replace("\n", " / ")))
        QtCore.QTimer.singleShot(STEP_MS, self._step)

    def _finish(self, problem=""):
        try:
            self._run.close()               # 途中なら、ここで背景の色などを戻して空のシーンにする
        except Exception:
            traceback.print_exc()
        self._run = None
        for path, (state, _text) in list(self._results.items()):
            if state == "work":
                self._results[path] = ("", "中止しました")
        for it in self._items():
            self._show_item(it)
        self.body.setEnabled(True)
        self.progress.hide()
        self.run_btn.setToolTip("チェックしたシーンを順に開き、クリプトのレイヤーを用意して、プレイブラストで書き出します。\n"
                                "シーンは保存しません。終わったら、Maya は新しい空のシーンになります。")
        self._update_button()
        done, failed = self._counts["done"], self._counts["error"]
        text = problem or "%s：%d シーンを書き出しました" % ("中止しました" if self._cancel else "終わりました", done)
        if failed:
            text += "。%d シーンは書き出せませんでした（一覧の × を見てください）" % failed
        self.set_status(text + "。")
        print("[%s] %s" % (TOOL_NAME, text))
        QtWidgets.QApplication.beep()

    def set_status(self, text):
        self.status.setText(common.breakable(text))

    # -- メニュー ------------------------------------------------------------
    def _versions(self):
        import maya.utils
        if self._run is None:
            maya.utils.executeDeferred(common.open_versions_dialog)

    def _about(self):
        QtWidgets.QMessageBox.about(
            self, TOOL_NAME,
            "%s %s\n\nフォルダの中のシーンを順に開き、キャラクターごとのクリプトのレンダーレイヤーを、プレイブラストで"
            "連番 PNG に書き出します。クリプトのレイヤーは CREATE_CRYPTO が作ります（セットで入ります）。" % (TOOL_NAME, __version__))

    def abort(self):
        """パネルを閉じるとき：書き出し中なら止めて、設定を戻す。"""
        if self._run is not None:
            run, self._run = self._run, None
            if not run.gi_running:          # 動いている途中なら、その段が終わったところで _step が止める
                run.close()


_panel = None


def close():
    global _panel
    if _panel is not None:
        try:
            _panel.abort()
        except Exception:
            traceback.print_exc()
    if cmds.workspaceControl(WORKSPACE, exists=True):
        cmds.deleteUI(WORKSPACE)
    _panel = None


def _open():
    panel = PlayblastPanel()
    panel.show(dockable=True, floating=True, width=WIDTH, height=HEIGHT, retain=False)
    try:
        cmds.workspaceControl(WORKSPACE, edit=True, initialWidth=WIDTH, minimumWidth=False, widthProperty="preferred")
    except RuntimeError:
        pass
    return panel


def show():
    """パネルを開く（開いていれば開き直す）。ドッキングせず、浮いたウィンドウで開く（利用者がドラッグすればドッキングできる）。"""
    global _panel
    close()
    _panel = _open()
    if not cmds.workspaceControl(WORKSPACE, query=True, floating=True):
        # Maya は前の状態を覚えていて、floating=True よりそちらを優先する。前がドッキングなら、それを消して開き直す
        # （前も浮いていたときは消さない。利用者が置いた場所と大きさで開く）。
        close()
        if cmds.workspaceControlState(WORKSPACE, exists=True):
            cmds.workspaceControlState(WORKSPACE, remove=True)
        _panel = _open()
    return _panel
