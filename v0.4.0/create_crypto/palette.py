# -*- coding: utf-8 -*-
"""クリプトの色を決める（Maya を使わない）。

色は乱数ではなく、ディスプレイレイヤーの名前（ネームスペースを除いた名前）から決める。
同じ名前のレイヤーは、どのシーンで実行しても同じ色になる。

- 色の表 PALETTE は固定（64 色）。並びを変えると、今までのシーンと色が変わるので変えない。
- 名前の CRC32 で表の位置を決め、ほかのレイヤーと同じ位置になったら次の位置へずらす。
  1 回の実行の中で、異なるレイヤーに同じ色が付くことはない。
- 背景（ほかのオブジェクト）は黒。黒は表に入れていない。
"""
from __future__ import annotations

import zlib

# 16 の色相 × 4 段（濃い・淡い・暗い・中間）。隣どうしの色が大きく違うように並べてある。
PALETTE = (
    "#ff1919", "#19ffff", "#8cff19", "#8c19ff", "#ffc619", "#1953ff", "#19ff53", "#ff19c6",
    "#ff7019", "#19a9ff", "#36ff19", "#e219ff", "#e2ff19", "#3619ff", "#19ffa9", "#ff1970",
    "#ffa28c", "#8ce9ff", "#b0ff8c", "#db8cff", "#fff88c", "#8c93ff", "#8cffbe", "#ff8ccd",
    "#ffcd8c", "#8cbeff", "#8cff93", "#ff8cf8", "#dbff8c", "#b08cff", "#8cffe9", "#ff8ca2",
    "#9e0808", "#089e9e", "#539e08", "#53089e", "#9e7908", "#082d9e", "#089e2d", "#9e0879",
    "#9e4008", "#08669e", "#1b9e08", "#8b089e", "#8b9e08", "#1b089e", "#089e66", "#9e0840",
    "#c76e5a", "#5ab2c7", "#7cc75a", "#a55ac7", "#c7c05a", "#5a60c7", "#5ac789", "#c75a97",
    "#c7975a", "#5a89c7", "#5ac760", "#c75ac0", "#a5c75a", "#7c5ac7", "#5ac7b2", "#c75a6e",
)
BACKGROUND = "#000000"


class TooManyLayers(ValueError):
    pass


def hex_to_rgb(hex_color):
    """'#rrggbb' -> (r, g, b)（0〜1）。"""
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def strip_namespace(name):
    """'SL:SnowLeopard:Hair_Layer' -> 'Hair_Layer'。"""
    return name.rsplit(":", 1)[-1]


def namespace_of(name):
    """'SL:Hair_Layer' -> 'SL'、'Hair_Layer' -> ''。"""
    return name.rsplit(":", 1)[0] if ":" in name else ""


def start_index(base_name):
    """名前から決まる、表の最初の位置。"""
    return zlib.crc32(base_name.encode("utf-8")) % len(PALETTE)


def assign(names, reserved=()):
    """コレクションの名前（ネームスペース付きでよい）の一覧 -> {名前: '#rrggbb'}。

    - 色はネームスペースを除いた名前で決まる（リファレンスで読んでも、直接開いても同じ色）。
    - 先に、名前ごとの最初の 1 つ（ネームスペースなしを優先）に色を決め、
      同じ名前がほかのネームスペースにもあるときは、そのあとで空いている色を割り当てる。
    - 異なるレイヤーに同じ色は付けない。
    - reserved：もう使っている色（ルールで決めてある色など）。これとは別の色にする。
    """
    names = list(dict.fromkeys(names))          # 重複を除き、順番は保つ
    used = [PALETTE.index(c) for c in dict.fromkeys(reserved) if c in PALETTE]
    if len(names) + len(used) > len(PALETTE):
        raise TooManyLayers("コレクションが %d 個あります。色は %d 色までです" % (len(names) + len(used), len(PALETTE)))

    def order(n):
        return (namespace_of(n) != "", namespace_of(n).lower(), namespace_of(n))

    first, rest, seen = [], [], set()
    for n in sorted(names, key=lambda n: (strip_namespace(n), order(n))):
        base = strip_namespace(n)
        (rest if base in seen else first).append(n)
        seen.add(base)
    out = {}
    for n in first + sorted(rest, key=lambda n: (order(n), strip_namespace(n))):
        i = _pick(start_index(strip_namespace(n)), used)
        used.append(i)
        out[n] = PALETTE[i]
    return out


# 見分けやすさ：すでに使った色とこれ以上離れている色を選ぶ（0〜765 くらい。redmean の距離）
MIN_DISTANCE = 180


def distance(a, b):
    """2 つの色の見た目の違い（redmean の近似。0〜約 765）。"""
    (r1, g1, b1), (r2, g2, b2) = [tuple(255 * v for v in hex_to_rgb(c)) for c in (a, b)]
    rm = (r1 + r2) / 2.0
    dr, dg, db = r1 - r2, g1 - g2, b1 - b2
    return ((2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db) ** 0.5


def _pick(start, used):
    """start から順に、使っていない色で、使った色と MIN_DISTANCE 以上離れている最初の色。
    なければ、使っていない色のうち、いちばん離れている色（同じなら start に近いほう）。"""
    n = len(PALETTE)
    best, best_d = None, -1.0
    for k in range(n):
        i = (start + k) % n
        if i in used:
            continue
        d = min((distance(PALETTE[i], PALETTE[j]) for j in used), default=1e9)
        if d >= MIN_DISTANCE:
            return i
        if d > best_d:
            best, best_d = i, d
    return best
