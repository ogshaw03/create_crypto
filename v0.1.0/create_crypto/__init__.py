# -*- coding: utf-8 -*-
"""CREATE_CRYPTO - ディスプレイレイヤーから、クリプトマットのようなレンダーレイヤーを作る（Maya 2025、2023 以降）。

Usage inside Maya::

    import create_crypto
    create_crypto.show()
"""
__version__ = "0.1.0"
TOOL_NAME = "CREATE_CRYPTO"


def show():
    from . import ui
    return ui.show()
