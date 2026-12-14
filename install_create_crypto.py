# -*- coding: utf-8 -*-
"""CREATE_CRYPTO のインストーラー。

このファイルを Maya（2025。2023 以降で動きます）のビューポートにドラッグ＆ドロップしてください。

ドロップすると「CREATE_CRYPTO のインストール」の画面が出ます。
* GitHub（https://github.com/ogshaw03/create_crypto）にあるバージョンの一覧から、入れるバージョンを選べます
  （新しいものも古いものも選べます）。選んだバージョンは <ユーザーの Maya フォルダ>/create_crypto/versions/ にダウンロードします。
* このファイルの隣に create_crypto フォルダがあるときは、そのフォルダをそのまま使うこともできます（インターネットなし）。

インストールでは、次のことをします。
1. Maya のモジュールファイル <ユーザーの Maya フォルダ>/modules/create_crypto.mod を作ります。
   これで Maya を再起動しても create_crypto が読み込めます。
2. 今開いているシェルフに「CREATE_CRYPTO」ボタンと、セットで入る「CRYPTO_PLAYBLAST」（書き出し）ボタンを追加します。
3. CREATE_CRYPTO を開きます（開いていた CREATE_CRYPTO は閉じて、選んだバージョンで開き直します）。

CREATE_CRYPTO の右上の ⋮ →「バージョン...」からも、同じ画面を開けます。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request

TOOL = "CREATE_CRYPTO"
PKG = "create_crypto"
MOD_NAME = "create_crypto.mod"
HERE = os.path.dirname(os.path.abspath(__file__)).replace("\\", "/")
GITHUB_REPO = "ogshaw03/create_crypto"
GITHUB_BRANCH = "main"
API = "https://api.github.com/repos/" + GITHUB_REPO
RAW = "https://raw.githubusercontent.com/%s/%s/" % (GITHUB_REPO, GITHUB_BRANCH)
TIMEOUT = 20
NOTES_FILE = "変更点.txt"           # in each release folder (make_release.py writes it from CHANGELOG.md)

# セットで入るツール。shelf: ボタンの名前と docTag、workspace: パネルの workspaceControl（インストールのときに閉じる）
TOOLS = [
    dict(pkg="create_crypto", shelf="CREATE_CRYPTO", short="CR", workspace="CreateCryptoPanelWorkspaceControl",
         note="CREATE_CRYPTO（キャラクターごとのクリプトのレンダーレイヤーを作る）を開きます"),
    dict(pkg="crypto_playblast", shelf="CRYPTO_PLAYBLAST", short="CPB", workspace="CryptoPlayblastPanelWorkspaceControl",
         note="CRYPTO_PLAYBLAST（フォルダの中のシーンのクリプトをプレイブラストで書き出す）を開きます"),
]

LAUNCH = '''import sys
_p = r"{root}"
if _p not in sys.path:
    sys.path.append(_p)
import {pkg}
{pkg}.show()
'''


# ---------------------------------------------------------------------------
# Qt (PySide6: Maya 2025+ / PySide2: Maya 2023-2024)
# ---------------------------------------------------------------------------
def _qt():
    try:
        from PySide6 import QtCore, QtWidgets
        from shiboken6 import wrapInstance
    except ImportError:
        from PySide2 import QtCore, QtWidgets
        from shiboken2 import wrapInstance
    return QtCore, QtWidgets, wrapInstance


def _exec(dialog):
    run = getattr(dialog, "exec", None) or getattr(dialog, "exec_")
    return run()


# ---------------------------------------------------------------------------
# versions
# ---------------------------------------------------------------------------
def version_of(root):
    """__version__ of the create_crypto folder under ``root`` (None when there is none)."""
    try:
        with open(os.path.join(root, PKG, "__init__.py"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("__version__"):
                    return line.split("=")[1].strip().strip("\"'")
    except (OSError, TypeError):
        pass
    return None


def version_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def tools_in(root):
    """TOOLS that are in ``root`` (v0.1.0 has create_crypto only)."""
    return [t for t in TOOLS if os.path.isfile(os.path.join(root, t["pkg"], "__init__.py"))]


def is_dev(root):
    """The development source (the release folders have no tests)."""
    return os.path.isdir(os.path.join(root, PKG, "tests"))


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": TOOL + "-installer",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def remote_versions():
    """Versions on GitHub, newest first: the release folders v<version>/."""
    items = json.loads(_get(API + "/contents/?ref=" + GITHUB_BRANCH).decode("utf-8"))
    vers = [d["name"][1:] for d in items
            if d.get("type") == "dir" and re.match(r"^v\d+(\.\d+)*$", d.get("name", ""))]
    return sorted(vers, key=version_key, reverse=True)


def release_notes():
    """{version: text} from the GitHub release pages (empty when none / offline)."""
    try:
        rels = json.loads(_get(API + "/releases?per_page=100").decode("utf-8"))
    except Exception:
        return {}
    return {r.get("tag_name", "").lstrip("v"): (r.get("body") or "").strip()
            for r in rels if r.get("tag_name")}


def folder_notes(version):
    """The 変更点.txt of the release folder v<version>/ on GitHub ("" when none)."""
    try:
        return _get(RAW + urllib.parse.quote("v%s/%s" % (version, NOTES_FILE))).decode("utf-8").strip()
    except Exception:
        return ""


def local_notes(root):
    try:
        with open(os.path.join(root, NOTES_FILE), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def versions_dir():
    import maya.cmds as cmds
    return os.path.join(cmds.internalVar(userAppDir=True), PKG, "versions").replace("\\", "/")


def download(version, progress=None, dest=None):
    """Download the release folder v<version>/ from GitHub to
    <versions_dir>/v<version>/ and return that folder.  An existing complete
    download is reused.  ``progress(done, total)``."""
    dest = dest or versions_dir()
    target = os.path.join(dest, "v" + version).replace("\\", "/")
    if version_of(target) == version and os.path.isfile(os.path.join(target, "install_create_crypto.py")):
        return target
    tree = json.loads(_get(API + "/git/trees/%s?recursive=1" % GITHUB_BRANCH).decode("utf-8"))
    prefix = "v%s/" % version
    files = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob" and t["path"].startswith(prefix)]
    if not files:
        raise RuntimeError("GitHub に v%s がありません" % version)
    if tree.get("truncated"):
        raise RuntimeError("GitHub のファイルの一覧が大きすぎて、全部を取れませんでした")
    part = target + ".part"
    if os.path.isdir(part):
        shutil.rmtree(part)
    for i, path in enumerate(files):
        data = _get(RAW + urllib.parse.quote(path))
        out = os.path.join(part, path[len(prefix):])
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(data)
        if progress:
            progress(i + 1, len(files))
    if version_of(part) != version:
        shutil.rmtree(part, ignore_errors=True)
        raise RuntimeError("ダウンロードした v%s の中身が正しくありません（create_crypto/__init__.py のバージョンが %s）"
                           % (version, version_of(part)))
    if os.path.isdir(target):
        shutil.rmtree(target)
    os.rename(part, target)
    return target


# ---------------------------------------------------------------------------
# module file / shelf
# ---------------------------------------------------------------------------
def mod_path():
    import maya.cmds as cmds
    return os.path.join(cmds.internalVar(userAppDir=True), "modules", MOD_NAME).replace("\\", "/")


def installed_root():
    """Root written in an existing create_crypto.mod (None when not installed)."""
    path = mod_path()
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("+"):
                parts = line.split(None, 3)
                return parts[3] if len(parts) > 3 else ""
    return ""


def _write_mod(root):
    path = mod_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("+ %s %s %s\n" % (TOOL, version_of(root) or "0.0.0", root))
        f.write("PYTHONPATH+:=.\n")
    return path


def _shelf_top():
    import maya.mel as mel
    return mel.eval("$_ogcc_tmp = $gShelfTopLevel")


def _remove_buttons():
    import maya.cmds as cmds
    top = _shelf_top()
    tags = [t["shelf"] for t in TOOLS]
    removed = 0
    for shelf in cmds.tabLayout(top, query=True, childArray=True) or []:
        for b in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
            if cmds.objectTypeUI(b) == "shelfButton" and cmds.shelfButton(b, query=True, docTag=True) in tags:
                cmds.deleteUI(b)
                removed += 1
    return removed


def _menu_items(root, pkg):
    """Right-click items of the shelf button."""
    dev = globals().get("_dev_menu_items")
    return dev(root, pkg) if dev is not None and is_dev(root) else []




def _add_buttons(root):
    import maya.cmds as cmds
    top = _shelf_top()
    shelf = cmds.tabLayout(top, query=True, selectTab=True)
    for tool in tools_in(root):
        cmds.setParent(top + "|" + shelf)
        _add_button(root, tool)
    cmds.saveAllShelves(top)
    return shelf


def _add_button(root, tool):
    import maya.cmds as cmds
    items = _menu_items(root, tool["pkg"])
    kwargs = dict(label=tool["shelf"], annotation=tool["note"],
                  command=LAUNCH.format(root=root, pkg=tool["pkg"]), sourceType="python", docTag=tool["shelf"])
    if items:
        kwargs.update(annotation=kwargs["annotation"] + "。右クリック：" + "・".join(t for t, _ in items),
                      menuItem=items, menuItemPython=list(range(len(items))))
    icon = "%s/%s/icons/%s.png" % (root, tool["pkg"], tool["pkg"])
    if os.path.isfile(icon):
        kwargs["image"] = icon
    else:
        kwargs.update(image="pythonFamily.png", imageOverlayLabel=tool["short"])
    return cmds.shelfButton(**kwargs)


def _message(text):
    import maya.cmds as cmds
    print("[CREATE_CRYPTO] " + text.replace("\n", " "))
    try:
        cmds.inViewMessage(assistMessage=text.replace("\n", "<br>"), position="midCenter", fade=True,
                           fadeStayTime=4000)
    except RuntimeError:
        pass


def _close_panels():
    """開いているパネル（workspaceControl）を全部閉じる。開いていたツールの pkg の一覧を返す。"""
    import maya.cmds as cmds
    opened = []
    for tool in TOOLS:
        try:
            if not cmds.workspaceControl(tool["workspace"], exists=True):
                continue
        except Exception:                    # no UI (mayapy)
            continue
        opened.append(tool["pkg"])
        try:
            sys.modules[tool["pkg"] + ".ui"].close()
        except Exception:
            pass
        if cmds.workspaceControl(tool["workspace"], exists=True):
            cmds.deleteUI(tool["workspace"])
    return opened


def _load(root):
    """Use the create_crypto under ``root`` in this Maya session: other
    create_crypto folders leave sys.path and the loaded modules are dropped."""
    norm = os.path.normcase(os.path.normpath(root))
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.normpath(p or ".")) == norm
                   or not os.path.isfile(os.path.join(p or ".", PKG, "__init__.py"))]
    if root not in sys.path:
        sys.path.insert(0, root)
    for pkg in [t["pkg"] for t in TOOLS]:
        for k in [k for k in list(sys.modules) if k == pkg or k.startswith(pkg + ".")]:
            del sys.modules[k]


# ---------------------------------------------------------------------------
def install(root=HERE, launch=True):
    """Register ``root`` (a folder with create_crypto/ and crypto_playblast/), add the shelf
    buttons and (optionally) open the panels that were open (CREATE_CRYPTO when none was)."""
    root = root.replace("\\", "/")
    if not version_of(root):
        raise RuntimeError("create_crypto フォルダが見つかりません: %s" % root)
    opened = _close_panels()
    path = _write_mod(root)
    _remove_buttons()
    shelf = _add_buttons(root)
    _load(root)
    _message("CREATE_CRYPTO v%s をインストールしました。\nシェルフ「%s」にボタンを追加しました。" % (version_of(root), shelf))
    print("[CREATE_CRYPTO] モジュールファイル: %s（%s）" % (path, root))
    if launch:
        import importlib
        names = [t["pkg"] for t in tools_in(root)]
        for pkg in [p for p in opened if p in names] or [PKG]:
            importlib.import_module(pkg).show()
    return path


def uninstall():
    """Remove the module file and the shelf buttons (downloaded versions are kept)."""
    import maya.cmds as cmds
    path = mod_path()
    if os.path.isfile(path):
        os.remove(path)
    removed = _remove_buttons()
    cmds.saveAllShelves(_shelf_top())
    _close_panels()
    _message("CREATE_CRYPTO をアンインストールしました。\nシェルフのボタン %d 個と、モジュールファイルを削除しました。" % removed)
    return removed


# ---------------------------------------------------------------------------
# the dialog
# ---------------------------------------------------------------------------
def _main_window():
    _QtCore, QtWidgets, wrapInstance = _qt()
    import maya.OpenMayaUI as omui
    return wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)


def make_dialog(parent=None, remote=None, notes=None):
    """The 「CREATE_CRYPTO のインストール」 dialog.  ``remote`` / ``notes``: the
    GitHub versions / release notes (read from GitHub when None)."""
    QtCore, QtWidgets, _wrap = _qt()

    dlg = QtWidgets.QDialog(parent or _main_window())
    dlg.setWindowTitle("CREATE_CRYPTO のインストール")
    dlg.resize(460, 420)
    lay = QtWidgets.QVBoxLayout(dlg)
    current = installed_root()
    cur_ver = version_of(current) if current else None
    if current:
        now = "インストール済み: v%s\n%s" % (cur_ver or "?", current)
    else:
        now = "まだインストールされていません。"
    lay.addWidget(QtWidgets.QLabel(now))
    lay.addWidget(QtWidgets.QLabel("入れるバージョンを選んでください。"))
    lst = QtWidgets.QListWidget()
    lay.addWidget(lst, 1)
    info = QtWidgets.QPlainTextEdit()
    info.setReadOnly(True)
    info.setMaximumHeight(130)
    lay.addWidget(info)
    error = ""
    if remote is None:
        try:
            remote = remote_versions()
        except Exception as exc:
            remote, error = [], str(exc)
    if notes is None:
        notes = release_notes() if remote else {}

    def add(text, kind, value, note):
        it = QtWidgets.QListWidgetItem(text)
        it.setData(QtCore.Qt.UserRole, (kind, value, note))
        lst.addItem(it)
        return it

    def same(a, b):
        return a and b and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))

    for i, v in enumerate(remote):
        tags = (["最新"] if i == 0 else []) + (["インストール済み"] if v == cur_ver and current
                                               and not is_dev(current) else [])
        # the release page's text, else the folder's 変更点.txt (read when chosen)
        add("v%s%s" % (v, ("（%s）" % "・".join(tags)) if tags else ""), "remote", v, notes.get(v) or None)
    local = version_of(HERE)
    if local:
        tags = ["このファイルのフォルダ"] + (["開発用"] if is_dev(HERE) else []) + (["インストール済み"] if same(current, HERE) else [])
        text = "ダウンロードせずに、このフォルダをそのまま使います:\n%s" % HERE
        if local_notes(HERE):
            text = local_notes(HERE) + "\n\n" + text
        add("v%s（%s）" % (local, "・".join(tags)), "local", HERE, text)
    if not remote:
        msg = "GitHub のバージョンの一覧を読めませんでした。" + ("\n" + error if error else "")
        it = add("（GitHub に接続できません）", "none", None, msg)
        it.setFlags(QtCore.Qt.NoItemFlags)

    def show_notes(it, _prev=None):
        if it is None:
            info.setPlainText("")
            return
        kind, value, note = it.data(QtCore.Qt.UserRole)
        if note is None:
            note = folder_notes(value) or "（変更点の説明はありません）"
            note += "\n\nGitHub の v%s/ をダウンロードしてインストールします。" % value
            it.setData(QtCore.Qt.UserRole, (kind, value, note))
        info.setPlainText(note)
    lst.currentItemChanged.connect(show_notes)
    for i in range(lst.count()):
        if lst.item(i).flags() & QtCore.Qt.ItemIsEnabled:
            lst.setCurrentRow(i)
            break

    row = QtWidgets.QHBoxLayout()
    b_install = QtWidgets.QPushButton("インストール")
    b_uninstall = QtWidgets.QPushButton("アンインストール")
    b_uninstall.setEnabled(current is not None)
    b_close = QtWidgets.QPushButton("閉じる")
    row.addWidget(b_uninstall)
    row.addStretch(1)
    row.addWidget(b_install)
    row.addWidget(b_close)
    lay.addLayout(row)
    dlg.result_root = None

    def do_install():
        it = lst.currentItem()
        if it is None or not (it.flags() & QtCore.Qt.ItemIsEnabled):
            return
        kind, value, _note = it.data(QtCore.Qt.UserRole)
        root = value
        try:
            if kind == "remote":
                bar = QtWidgets.QProgressDialog("v%s をダウンロードしています..." % value, None, 0, 100, dlg)
                bar.setWindowTitle(TOOL)
                bar.setMinimumDuration(0)

                def progress(done, total):
                    bar.setValue(int(100.0 * done / total))
                    QtWidgets.QApplication.processEvents()
                try:
                    root = download(value, progress)
                finally:
                    bar.close()
            install(root)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(dlg, TOOL, "インストールできませんでした:\n%s" % exc)
            return
        dlg.result_root = root
        dlg.accept()

    def do_uninstall():
        if QtWidgets.QMessageBox.question(dlg, TOOL, "CREATE_CRYPTO をアンインストールしますか？\n"
                                          "（シェルフのボタンとモジュールファイルを削除します）") \
                != QtWidgets.QMessageBox.Yes:
            return
        uninstall()
        dlg.accept()

    b_install.clicked.connect(do_install)
    b_uninstall.clicked.connect(do_uninstall)
    b_close.clicked.connect(dlg.reject)
    lst.itemDoubleClicked.connect(lambda _it: do_install())
    dlg.list_widget, dlg.info, dlg.install_button = lst, info, b_install
    return dlg


def show_dialog(parent=None):
    return _exec(make_dialog(parent))


def onMayaDroppedPythonFile(obj):
    """Called by Maya when this file is dropped onto the viewport."""
    show_dialog()
    return True
