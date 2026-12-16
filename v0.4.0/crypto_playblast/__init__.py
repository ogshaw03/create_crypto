# -*- coding: utf-8 -*-
"""CRYPTO_PLAYBLAST - フォルダの中のシーンを順に開いて、クリプトのレンダーレイヤーをプレイブラストで書き出す。

クリプトのレイヤーを作る処理はここには持たない。セットで入る create_crypto を呼ぶ（版もいつも同じ）。

Usage inside Maya::

    import crypto_playblast
    crypto_playblast.show()
"""
from create_crypto import __version__  # noqa: F401

TOOL_NAME = "CRYPTO_PLAYBLAST"


def show():
    from . import ui
    return ui.show()
