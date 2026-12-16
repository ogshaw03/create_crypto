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


def releases():
    """GitHub のリリースのページ（下書きは除く）。[{version, body, date}]（新しい順。読めないときは例外）。
    date は公開日（YYYY-MM-DD）。"""
    rels = json.loads(_get(API + "/releases?per_page=100").decode("utf-8"))
    out = []
    for r in rels:
        if r.get("draft") or not r.get("tag_name"):
            continue
        out.append(dict(version=r["tag_name"].lstrip("v"), body=(r.get("body") or "").strip(),
                        date=(r.get("published_at") or "")[:10]))
    return sorted(out, key=lambda r: version_key(r["version"]), reverse=True)


def release_notes():
    """{version: text} from the GitHub release pages (empty when none / offline)."""
    try:
        return {r["version"]: r["body"] for r in releases()}
    except Exception:
        return {}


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
# 変更点の見せ方（GitHub のリリースのページに寄せる。Qt の QTextBrowser に setHtml）
# ---------------------------------------------------------------------------
GREY, GREEN, LINK = "#8b949e", "#238636", "#58a6ff"


def _esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _inline(text):
    """1 行の中：**太字**・`コード`・[文字](URL)・裸の URL。HTML の文字はエスケープする。"""
    out, pos = [], 0
    pat = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?://[^)\s]+)\)|(https?://[^\s<>()]+)")
    for m in pat.finditer(text):
        out.append(_esc(text[pos:m.start()]))
        if m.group(1) is not None:
            out.append("<b>%s</b>" % _esc(m.group(1)))
        elif m.group(2) is not None:
            out.append('<code style="background-color:#2d333b;">%s</code>' % _esc(m.group(2)))
        elif m.group(3) is not None:
            out.append('<a href="%s" style="color:%s;">%s</a>' % (_esc(m.group(4)), LINK, _esc(m.group(3))))
        else:
            out.append('<a href="%s" style="color:%s;">%s</a>' % (_esc(m.group(5)), LINK, _esc(m.group(5))))
        pos = m.end()
    out.append(_esc(text[pos:]))
    return "".join(out)


def _old_heading(line, nxt):
    """古い書き方の見出し：箇条書きのすぐ上の短い行（40 字以下、。：で終わらない）。"""
    s = line.strip()
    return bool(s) and len(s) <= 40 and not s.startswith(("-", "#")) and not s.endswith(("。", "：", ":")) \
        and nxt.lstrip().startswith("- ")


def markdown_html(body, title=""):
    """変更点の本文（Markdown）を HTML にする。1 行目が題（「<TOOL> v<ver>」）と同じなら出さない。"""
    lines = (body or "").replace("\r\n", "\n").split("\n")
    if lines and title and lines[0].strip() == title.strip():
        lines = lines[1:]
    html, depth, open_li = [], 0, False

    def close_lists(to=0):
        nonlocal depth, open_li
        while depth > to:
            html.append("</li></ul>" if open_li or depth > to + 1 else "</ul>")
            depth -= 1
            open_li = depth > 0
        if depth == 0:
            open_li = False

    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        s = line.strip()
        if not s:
            continue
        indent = len(line) - len(line.lstrip(" "))
        head = re.match(r"^(#{1,3})\s+(.*)$", s)
        if s == "変更点" and not line.startswith(" "):
            head = re.match(r"^(##)\s*(.*)$", "## 変更点")
        elif not head and indent == 0 and _old_heading(line, nxt):
            head = re.match(r"^(###)\s*(.*)$", "### " + s)
        if head and indent == 0:
            close_lists()
            level = len(head.group(1))
            size = {1: 18, 2: 16, 3: 14}[level]
            html.append('<p style="font-size:%dpx; font-weight:bold; margin-top:14px; margin-bottom:4px;">%s</p>'
                        % (size, _inline(head.group(2))))
            if level <= 2:
                html.append("<hr>")
            continue
        if s.startswith("- ") or s == "-":
            level = 1 if indent < 2 else 2
            if level > depth:
                while depth < level:
                    html.append('<ul style="margin-top:2px; margin-bottom:2px;">')
                    depth += 1
            else:
                if level < depth:
                    close_lists(level)
                html.append("</li>")
            html.append("<li>%s" % _inline(s[2:]))
            open_li = True
            continue
        if indent > 0 and depth > 0 and open_li:        # 同じ項目の続きの行
            html.append("<br>%s" % _inline(s))
            continue
        close_lists()
        html.append("<p>%s</p>" % _inline(s))
    close_lists()
    return "".join(html)


def notes_html(body, title, ver, date="", latest=False, footer=""):
    """GitHub のリリースのページのような HTML。題（大きな太字）・灰色の行（緑の「最新」・ver・「<日付> 公開」）・線・本文・灰色の下の文。"""
    meta = []
    if latest:
        meta.append('<span style="background-color:%s; color:#ffffff;">&nbsp;最新&nbsp;</span>' % GREEN)
    if ver:
        meta.append(_esc(ver))
    if date:
        meta.append("%s 公開" % _esc(date))
    html = ['<p style="font-size:20px; font-weight:bold; margin-bottom:2px;">%s</p>' % _esc(title)]
    if meta:
        html.append('<p style="color:%s; margin-top:0px;">%s</p>' % (GREY, "&nbsp;&nbsp;".join(meta)))
    html.append("<hr>")
    html.append(markdown_html(body, title))
    if footer:
        html.append('<p style="color:%s; margin-top:12px;">%s</p>' % (GREY, _esc(footer).replace("\n", "<br>")))
    return "".join(html)


def notes_view():
    """変更点を出す欄（読むだけ。リンクはブラウザで開く）。"""
    _QtCore, QtWidgets, _w = _qt()
    view = QtWidgets.QTextBrowser()
    view.setOpenExternalLinks(True)
    view.setReadOnly(True)
    return view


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
    """The 「CREATE_CRYPTO のインストール」 dialog.  ``remote`` / ``notes``: the GitHub versions /
    release pages (releases() の一覧。read from GitHub when None)."""
    QtCore, QtWidgets, _wrap = _qt()

    dlg = QtWidgets.QDialog(parent or _main_window())
    dlg.setWindowTitle("CREATE_CRYPTO のインストール")
    dlg.resize(540, 640)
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
    info = notes_view()
    lay.addWidget(info, 3)                          # 一覧の 3 倍の高さ
    error = ""
    if remote is None:
        try:
            remote = remote_versions()
        except Exception as exc:
            remote, error = [], str(exc)
    if notes is None:
        try:
            notes = releases() if remote else []
        except Exception:
            notes = []
    pages = {r["version"]: r for r in notes}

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
        page = pages.get(v) or {}
        # the release page's text, else the folder's 変更点.txt (read when chosen)
        add("v%s%s" % (v, ("（%s）" % "・".join(tags)) if tags else ""), "remote", v,
            dict(body=page.get("body") or None, date=page.get("date", ""), latest=i == 0))
    local = version_of(HERE)
    if local:
        tags = ["このファイルのフォルダ"] + (["開発用"] if is_dev(HERE) else []) + (["インストール済み"] if same(current, HERE) else [])
        add("v%s（%s）" % (local, "・".join(tags)), "local", HERE,
            dict(html=notes_html(local_notes(HERE), "%s v%s" % (TOOL, local), "%s（%s）" % (local, "・".join(tags)),
                                 footer="ダウンロードせずに、このフォルダをそのまま使います:\n%s" % HERE)))
    if not remote:
        msg = "GitHub のバージョンの一覧を読めませんでした。" + ("\n" + error if error else "")
        it = add("（GitHub に接続できません）", "none", None, dict(html="<p>%s</p>" % _esc(msg).replace("\n", "<br>")))
        it.setFlags(QtCore.Qt.NoItemFlags)

    def show_notes(it, _prev=None):
        if it is None:
            info.setHtml("")
            return
        kind, value, note = it.data(QtCore.Qt.UserRole)
        if "html" not in note:
            body = note["body"] or folder_notes(value) or "（変更点の説明はありません）"
            note = dict(note, html=notes_html(body, "%s v%s" % (TOOL, value), "v" + value, note["date"], note["latest"],
                                              "GitHub の v%s/ をダウンロードしてインストールします。" % value))
            it.setData(QtCore.Qt.UserRole, (kind, value, note))
        info.setHtml(note["html"])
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
        root = download_and_install(value, dlg) if kind == "remote" else _install_or_warn(value, dlg)
        if root:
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


def _install_or_warn(root, parent):
    _QtCore, QtWidgets, _w = _qt()
    try:
        install(root)
    except Exception as exc:
        QtWidgets.QMessageBox.warning(parent, TOOL, "インストールできませんでした:\n%s" % exc)
        return None
    return root


def download_and_install(version, parent=None):
    """GitHub の v<version>/ をダウンロードして（進捗のダイアログ）、インストールする。
    戻り値：入れたフォルダ。失敗したら知らせて None。"""
    _QtCore, QtWidgets, _w = _qt()
    try:
        bar = QtWidgets.QProgressDialog("v%s をダウンロードしています..." % version, None, 0, 100, parent)
        bar.setWindowTitle(TOOL)
        bar.setMinimumDuration(0)

        def progress(done, total):
            bar.setValue(int(100.0 * done / total))
            QtWidgets.QApplication.processEvents()
        try:
            root = download(version, progress)
        finally:
            bar.close()
    except Exception as exc:
        QtWidgets.QMessageBox.warning(parent, TOOL, "インストールできませんでした:\n%s" % exc)
        return None
    return _install_or_warn(root, parent)


def show_dialog(parent=None):
    return _exec(make_dialog(parent))


# ---------------------------------------------------------------------------
# 新しいバージョンのお知らせ（パネルを開いたとき。check_new_version から）
# ---------------------------------------------------------------------------
CHECK_DATE = TOOL + "_updateCheckDate"     # optionVar：今日もう確かめたか（YYYY-MM-DD）
SKIP = TOOL + "_updateSkip"                # optionVar：「この版は知らせない」にした版
MAX_NOTES = 5
_jobs = []                                  # 動いている確かめ（スレッドとタイマーを生かしておく）


def _today():
    import datetime
    return datetime.date.today().isoformat()


def _option(name):
    import maya.cmds as cmds
    return cmds.optionVar(query=name) if cmds.optionVar(exists=name) else ""


def _fetch(current):
    """GitHub から：版の一覧と、今より新しい版の変更点。{versions, releases}（読めないときは例外）。"""
    vers = remote_versions()
    try:
        rels = releases()
    except Exception:
        rels = []
    have = {r["version"] for r in rels}
    for v in vers:                                  # リリースのページがない版は 変更点.txt
        if version_key(v) > version_key(current) and v not in have:
            rels.append(dict(version=v, body=folder_notes(v), date=""))
    return dict(versions=vers, releases=rels)


def check_for_update(force=False, fetch=None, on_done=None):
    """GitHub に今より新しい版があれば、お知らせ（make_update_dialog）を出す。Maya は待たせない。

    開発版・版が読めない・今日もう確かめたときは見ない（force で必ず見る）。fetch：GitHub を読む代わり（確かめ用。
    {versions, releases} を返す関数）。on_done(お知らせの画面か None)：終わったとき。"""
    import threading
    QtCore, _QtWidgets, _w = _qt()
    import maya.cmds as cmds
    current = version_of(HERE)
    if not force and (is_dev(HERE) or not current or _option(CHECK_DATE) == _today()):
        if on_done:
            on_done(None)
        return None
    box = {}

    def work():
        try:
            box["data"] = (fetch or _fetch)(current or "0")
        except Exception as exc:
            box["error"] = exc
    th = threading.Thread(target=work, name=TOOL + "-update-check")
    th.daemon = True
    th.start()
    timer = QtCore.QTimer()
    job = dict(thread=th, timer=timer, left=int(3 * TIMEOUT * 1000 / 250))

    def finish(dlg):
        timer.stop()
        if job in _jobs:
            _jobs.remove(job)
        if on_done:
            on_done(dlg)

    def poll():
        job["left"] -= 1
        if th.is_alive():
            if job["left"] <= 0:
                print("[%s] 新しいバージョンを確かめられませんでした（時間切れ）" % TOOL)
                finish(None)
            return
        if "error" in box:
            print("[%s] 新しいバージョンを確かめられませんでした: %s" % (TOOL, box["error"]))
            finish(None)
            return
        cmds.optionVar(stringValue=(CHECK_DATE, _today()))
        data = box["data"]
        newer = sorted([v for v in data["versions"] if version_key(v) > version_key(current or "0")],
                       key=version_key, reverse=True)
        dlg = None
        if newer and newer[0] != _option(SKIP):
            dlg = make_update_dialog(current, newer, data.get("releases") or [])
            dlg.show()
        finish(dlg)
    timer.timeout.connect(poll)
    timer.start(250)
    _jobs.append(job)
    return job


def make_update_dialog(current, newer, rels, parent=None):
    """「CREATE_CRYPTO の新しいバージョン」（モーダルにしない）。newer：今より新しい版（新しい順）。"""
    QtCore, QtWidgets, _w = _qt()
    import maya.cmds as cmds
    latest = newer[0]
    pages = {r["version"]: r for r in rels}
    dlg = QtWidgets.QDialog(parent or _main_window())
    dlg.setWindowTitle("%s の新しいバージョン" % TOOL)
    dlg.setModal(False)
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
    dlg.resize(540, 600)
    lay = QtWidgets.QVBoxLayout(dlg)
    head = QtWidgets.QLabel("%s の新しいバージョン <b>v%s</b> があります（いま使っているのは v%s）。"
                            % (TOOL, _esc(latest), _esc(current or "?")))
    head.setWordWrap(True)
    lay.addWidget(head)
    view = notes_view()
    html = []
    for v in newer[:MAX_NOTES]:
        page = pages.get(v) or {}
        html.append(notes_html(page.get("body") or "（変更点の説明はありません）", "%s v%s" % (TOOL, v), "v" + v,
                               page.get("date", ""), v == latest))
    if len(newer) > MAX_NOTES:
        html.append('<p style="color:%s;">ほかに %d 個の版があります（「バージョン...」で見られます）。</p>'
                    % (GREY, len(newer) - MAX_NOTES))
    view.setHtml('<br>'.join(html))
    lay.addWidget(view, 1)
    foot = QtWidgets.QLabel("「v%s をインストール」で、ダウンロードしてすぐ切り替えます（ほかの版は「バージョン...」から）。" % latest)
    foot.setWordWrap(True)
    lay.addWidget(foot)
    row = QtWidgets.QHBoxLayout()
    b_skip = QtWidgets.QPushButton("この版は知らせない")
    b_later = QtWidgets.QPushButton("あとで")
    b_versions = QtWidgets.QPushButton("バージョン...")
    b_install = QtWidgets.QPushButton("v%s をインストール" % latest)
    b_install.setDefault(True)
    b_install.setAutoDefault(True)
    row.addWidget(b_skip)
    row.addStretch(1)
    for b in (b_later, b_versions, b_install):
        row.addWidget(b)
    lay.addLayout(row)
    buttons = (b_skip, b_later, b_versions, b_install)

    def do_install():
        for b in buttons:
            b.setEnabled(False)
        root = download_and_install(latest, dlg)
        if root:
            dlg.close()
        else:
            for b in buttons:
                b.setEnabled(True)

    def do_versions():
        import maya.utils
        dlg.close()
        maya.utils.executeDeferred(show_dialog)

    def do_skip():
        cmds.optionVar(stringValue=(SKIP, latest))
        dlg.close()

    b_install.clicked.connect(do_install)
    b_versions.clicked.connect(do_versions)
    b_later.clicked.connect(dlg.close)
    b_skip.clicked.connect(do_skip)
    dlg.view, dlg.versions = view, list(newer)
    dlg.skip_button, dlg.later_button, dlg.versions_button, dlg.install_button = buttons
    return dlg


def onMayaDroppedPythonFile(obj):
    """Called by Maya when this file is dropped onto the viewport."""
    show_dialog()
    return True
