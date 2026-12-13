# -*- coding: utf-8 -*-
"""study-area-figure-suite 共享库

提供：
  - 配置读取（含默认值深合并、路径解析、省名别名解析）
  - 椭球 Albers 等积圆锥投影（WGS84，标准纬线 25°N/47°N，中央经线 105°E）
  - 研究区范围 / 刻度间隔 / 比例尺长度的自动推算
  - 省名标注锚点自动定位（最大内切点）与重叠避让
  - 经纬框、格网、指北针、比例尺等版式配件
  - 多部件 shapefile 读取（自动试 utf-8 / gbk）
  - 省界栅格化（PIL，用于把 DEM/CLCD 裁到研究区内）
"""
import os
import json
import math
import copy

import numpy as np
import shapefile

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(SKILL_DIR, "assets")

# ----------------------------------------------------------------------------
# 默认配置：任何字段缺省都回落到这里
# ----------------------------------------------------------------------------
DEFAULTS = {
    "study": {
        "name": "STUDY",                 # 英文简称，用于图例 "Upstream of STUDY"
        "name_cn": "研究区",
        "provinces": [],                 # 省名列表，接受 "云南"/"云南省"/"Yunnan"/"53"
        "labels": {},                    # {"Sichuan": [102.7, 30.8]}，留空则自动定位
        "groups": {},                    # {"云南": "Upstream"}，用于图 b 分段彩色省界
        "group_colors": {"Upstream": "#E75480", "Midstream": "#2E86AB",
                         "Downstream": "#6BBF59"},
        "nodata_units": [],              # 图 b 打斜线的单元（如 "甘孜藏族自治州"）
    },
    "paths": {
        "work_dir": "",                  # 输出目录（必填）
        "admin_shp_dir": "",             # GS(2024)0650 shp 目录（省/市界，必填）
        "china_shp_dir": "",             # GS(2025)5996 目录（国界/海岸线/十段线/省界，可空）
        "dem_dir": "",                   # DEM_*.tif 瓦片目录
        "clcd_tif": "",                  # 全国 CLCD 年度 tif
        "river_shp": "",                 # 一级河流线（图 e 用，可空）
    },
    "layout": {
        "extent": None,                  # [lon0, lon1, lat0, lat1]，null = 按省界自动
        "extent_pad": 0.02,              # 自动范围的相对留白（按长边比例，夹在 0.08~1.2°）
        "snap": 0.1,                     # 自动范围外扩对齐到 0.1°
        "res": 0.01,                     # 预处理栅格分辨率（度）
        "scalebar_km": None,             # null = 自动
        "grid": True,
        "north": True,
        "label_fontsize": 9.0,
        "label_autoplace": True,         # 配置未给 labels 时是否自动定位
        "city_lines": True,              # 图 c/d 叠加地级单元界线
        "trim": True,                    # 保存时按实际画面裁边，去掉图框外死白
        "pad_mm": 2.6,                   # 裁边后四周保留的边距（mm）
    },
    "rivers": {
        "mode": "auto",                  # auto | corridor | none
        "corridor": [],                  # [[lon,lat], ...] auto 模式下按走廊筛干流
        "min_length_km": 15.0,           # 普通河段最短长度过滤
    },
    "figures": {"a": True, "b": True, "c": True, "d": True},
    "dpi": {"a": 300, "b": 300, "c": 300, "d": 300},
    "titles": {"a": "", "b": "", "c": "", "d": ""},   # 图 a 默认不画标题，需要时填字符串
    "size": {                            # 画布尺寸（英寸）
        "a": 4.40,                       # 宽度，高度按版图比例自动算
        "b": [9.0, 4.85],
        "c": [9.0, 5.25],
        "d": [9.0, 5.25],
    },
    "style": {
        "font": ["Times New Roman", "SimSun"],   # matplotlib 3.6+ 支持按字回退
        "prov_lw": 0.8,
        "edge_color": "#4d4d4d",
        "study_color": "#C8702F",
    },
    "china_map": {                       # 图 a 全国底图配件
        "rivers": True,                  # 叠加一级河流
        "capital": [116.3683, 39.9151],  # 首都位置（null 则不画，也不进图例）
        "capital_label": False,          # 是否标 "Beijing"
        "star_frac": 0.016,              # 五角星半径（占图宽比例）
        "islet_km2": 2000.0,             # 面积小于该值的环按岛礁加深轮廓（含海中小礁盘）
        "islet_lw": 0.50,                # 岛礁轮廓线宽（pt，按数据边界绘制）
        "approval_no": "GS(2025)5996",   # 审图号（右下角，前置英文标签）；null 则不画
    },
}


def _deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path):
    """读 JSON 配置并与 DEFAULTS 深合并；work_dir 相对路径按配置文件所在目录解析。"""
    path = os.path.abspath(path)
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    cfg = _deep_merge(DEFAULTS, raw)
    base = os.path.dirname(path)
    for k, v in list(cfg["paths"].items()):
        if v and not os.path.isabs(v) and not (len(v) > 1 and v[1] == ":"):
            cfg["paths"][k] = os.path.normpath(os.path.join(base, v))
    cfg["_config_path"] = path
    return cfg


def work_dir(cfg):
    wd = cfg["paths"]["work_dir"]
    if not wd:
        raise SystemExit("配置缺少 paths.work_dir")
    os.makedirs(wd, exist_ok=True)
    return wd


def out_path(cfg, name):
    return os.path.join(work_dir(cfg), name)


def save_fig(fig, path, dpi=None, cfg=None, pad_mm=None):
    """保存时按真实落墨范围裁边，四周只留统一 mm 边距。

    画布尺寸按"最宽情形"（11 省横版）定死 9×5.25 in，而图框用等比例坐标，
    研究区一换成单个省，图框就被压窄，左右各剩 15% 左右的死白；图 e 的 3D
    画布同理，而且 mplot3d 的 tight bbox 读的是那个超尺寸轴框、不是真实画面，
    所以这里不走 bbox_inches，而是先把整幅画布渲染出来，再按像素找非白范围裁剪。
    纯裁切不重采样，分辨率与线宽都不变。
    """
    import io as _io
    from PIL import Image as _Image
    lay = (cfg or {}).get("layout", {})
    pad_mm = float(lay.get("pad_mm", 2.6)) if pad_mm is None else float(pad_mm)
    if not lay.get("trim", True):
        fig.savefig(path, dpi=dpi, facecolor="white")
        return None
    dpi = int(dpi or fig.dpi)
    pad_in = pad_mm / 25.4
    # 第一步：按轴框范围 + 一圈 pad 渲染。图 e 的 3D 轴故意超出画布（为了填满画面），
    # 直接渲染画布会把溢出部分切掉；而只按 tightbbox 渲染又会让内容贴着图像边缘、
    # 后面再补边距就没料可加，所以先多渲染一圈 pad。
    from matplotlib.transforms import Bbox as _Bbox
    fig.canvas.draw()
    bb = fig.get_tightbbox(fig.canvas.get_renderer())
    eb = _Bbox.from_extents(bb.x0 - pad_in, bb.y0 - pad_in,
                            bb.x1 + pad_in, bb.y1 + pad_in)
    buf = _io.BytesIO()
    fig.savefig(buf, dpi=dpi, facecolor="white", format="png",
                bbox_inches=eb, pad_inches=0)
    buf.seek(0)
    im = _Image.open(buf).convert("RGB")
    arr = np.asarray(im)
    ink = (arr < 250).any(2)
    cols = np.where(ink.any(0))[0]
    rows = np.where(ink.any(1))[0]
    if len(cols) == 0 or len(rows) == 0:
        im.save(path, dpi=(dpi, dpi))
        return None
    pad = int(round(pad_mm / 25.4 * dpi))
    box = (max(0, cols.min() - pad), max(0, rows.min() - pad),
           min(im.width, cols.max() + 1 + pad), min(im.height, rows.max() + 1 + pad))
    im.crop(box).save(path, dpi=(dpi, dpi))
    return box


def meta_and_extent(cfg, prov_shapes):
    """优先用 s0_prepare 写下的 prep_meta.json，缺省时按省界现算。"""
    p = os.path.join(work_dir(cfg), "prep_meta.json")
    meta = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            meta = json.load(f)
    ext = tuple(meta["extent"]) if meta.get("extent") else auto_extent(cfg, prov_shapes)
    return meta, reserve_bottom_band(cfg, prov_shapes, ext)


def reserve_bottom_band(cfg, prov_shapes, ext):
    """图幅底部没有空白放比例尺时，向南扩一条空白带。

    比例尺固定画在底部居中，若那里正好是研究区（如四川南端的攀枝花一带），
    宁可让版图向下多留一条白边，也不让比例尺压在地形上。
    band = 底部预留高度占图高的比例；expansion 超过图高 18% 则放弃，
    交给 draw_scalebar 去图内找别的空白处。
    """
    lay = cfg["layout"]
    if lay.get("extent") or lay.get("bar_band") is False:
        return ext
    band = float(lay.get("bar_band", 0.088) or 0.0)
    if band <= 0:
        return ext
    lon0, lon1, lat0, lat1 = ext
    sy = lat1 - lat0
    m = coarse_mask(prov_shapes, (lon0, lon1, lat0, lat1))
    H, W = m.shape
    sub = m[:, int(0.26 * W):int(0.74 * W)]
    rows = np.where(sub.any(axis=1))[0]
    if rows.size == 0:
        return ext
    ymin_c = lat1 - (rows.max() + 1.0) / H * sy      # 中央带最南的陆地点
    need = (ymin_c - band * lat1) / (1.0 - band)
    if need >= lat0 - 0.01 or (lat0 - need) > 0.18 * sy:
        return ext
    snap = float(lay.get("snap", 0.1))
    lat0n = math.floor(need / snap) * snap
    if lat0 - lat0n < 0.05:
        return ext
    print("[范围] 底部为比例尺预留空白带，纬度下限 %.2f → %.2f" % (lat0, lat0n), flush=True)
    return (lon0, lon1, round(lat0n, 4), lat1)


# ----------------------------------------------------------------------------
# 省名表
# ----------------------------------------------------------------------------
_TABLE_CACHE = None


def province_table():
    global _TABLE_CACHE
    if _TABLE_CACHE is None:
        with open(os.path.join(ASSETS, "province_codes.json"), encoding="utf-8") as f:
            _TABLE_CACHE = json.load(f)
    return _TABLE_CACHE


def _norm_name(s):
    s = str(s).strip()
    for suf in ("壮族自治区", "回族自治区", "维吾尔自治区", "自治区",
                "特别行政区", "省", "市"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    return s


def resolve_provinces(cfg):
    """把配置里的省名解析成 {shp_name: {"code","en"}}。

    接受 "云南" / "云南省" / "Yunnan" / "53"。返回顺序按配置顺序。
    """
    table = province_table()
    alias = {}
    for shp_name, info in table.items():
        alias[shp_name] = shp_name
        alias[_norm_name(shp_name)] = shp_name
        alias[str(info["code"])] = shp_name
        alias[info["en"].lower()] = shp_name

    out = {}
    bad = []
    for p in cfg["study"]["provinces"]:
        key = str(p).strip()
        hit = alias.get(key) or alias.get(key.lower()) or alias.get(_norm_name(key))
        if hit is None:
            bad.append(p)
        else:
            out[hit] = table[hit]
    if bad:
        raise SystemExit("无法识别的省名：%s（可用中文全称/简称/英文/两位编码）"
                         % "、".join(map(str, bad)))
    if not out:
        raise SystemExit("配置 study.provinces 为空")
    return out


# ----------------------------------------------------------------------------
# 椭球 Albers 等积圆锥投影
# ----------------------------------------------------------------------------
class Albers:
    """Snyder 椭球公式；与 ArcGIS Albers_Conic_Equal_Area 偏差 < 1e-3 m。"""

    def __init__(self, lon0=105.0, lat1=25.0, lat2=47.0, a=6378137.0,
                 f=1.0 / 298.257223563):
        self.a = a
        self.e2 = 2.0 * f - f * f
        self.e = math.sqrt(self.e2)
        self.lon0 = math.radians(lon0)
        p1, p2 = math.radians(lat1), math.radians(lat2)
        m1, m2 = self._m(p1), self._m(p2)
        q1, q2 = self._q(p1), self._q(p2)
        self.n = (m1 * m1 - m2 * m2) / (q2 - q1)
        self.C = m1 * m1 + self.n * q1
        self.rho0 = a * math.sqrt(self.C - self.n * self._q(0.0)) / self.n

    def _m(self, phi):
        return math.cos(phi) / math.sqrt(1.0 - self.e2 * math.sin(phi) ** 2)

    def _q(self, phi):
        s = math.sin(phi)
        es = self.e * s
        return (1.0 - self.e2) * (s / (1.0 - self.e2 * s * s)
                                  - (1.0 / (2.0 * self.e)) * math.log((1.0 - es) / (1.0 + es)))

    def __call__(self, lon, lat):
        lon = np.atleast_1d(np.asarray(lon, dtype=float))
        lat = np.atleast_1d(np.asarray(lat, dtype=float))
        q = np.array([self._q(float(v)) for v in np.radians(lat)])
        rho = self.a * np.sqrt(self.C - self.n * q) / self.n
        th = self.n * (np.radians(lon) - self.lon0)
        return rho * np.sin(th), self.rho0 - rho * np.cos(th)

    def project_ring(self, ring):
        x, y = self(np.asarray(ring)[:, 0], np.asarray(ring)[:, 1])
        return np.column_stack([x, y])


# ----------------------------------------------------------------------------
# shapefile 读取
# ----------------------------------------------------------------------------
def read_shp(path, encoding=None):
    """返回 [(record_dict, shape), ...]；编码依次尝试 utf-8 / gbk。"""
    if not os.path.exists(path) and not os.path.exists(path + ".shp"):
        raise SystemExit("找不到 shapefile：%s" % path)
    last = None
    for enc in ([encoding] if encoding else ["utf-8", "gbk"]):
        try:
            r = shapefile.Reader(path, encoding=enc)
            return [(sr.record.as_dict(), sr.shape) for sr in r.iterShapeRecords()]
        except Exception as ex:  # noqa: BLE001
            last = ex
    raise SystemExit("读取失败 %s：%s" % (path, last))


def split_runs(seg, max_deg=0.08):
    """把折线在"跳点"处切开。

    十段线、海岸线这类线要素，一条记录里常存着好几段互不相连的短线，
    点是按顺序堆在一起的（相邻点相距 1° 以上）。直接连起来画会出现
    横穿海面的假线，必须在这里断开。
    """
    seg = np.asarray(seg, dtype=float)
    if len(seg) < 2:
        return []
    step = np.hypot(np.diff(seg[:, 0]), np.diff(seg[:, 1]))
    brk = np.where(step > max_deg)[0]
    if len(brk) == 0:
        return [seg]
    runs, start = [], 0
    for b in brk:
        if b - start + 1 >= 2:
            runs.append(seg[start:b + 1])
        start = b + 1
    if len(seg) - start >= 2:
        runs.append(seg[start:])
    return runs


def shp_rings(shape, min_pts=2):
    pts = shape.points
    idx = list(shape.parts) + [len(pts)]
    for i in range(len(idx) - 1):
        seg = pts[idx[i]: idx[i + 1]]
        if len(seg) >= min_pts:
            yield np.asarray(seg, dtype=float)


def poly_area(ring):
    x, y = ring[:, 0], ring[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def bbox_of(shapes):
    x0 = y0 = float("inf")
    x1 = y1 = -float("inf")
    for sh in shapes:
        b = sh.bbox
        x0 = min(x0, b[0]); y0 = min(y0, b[1])
        x1 = max(x1, b[2]); y1 = max(y1, b[3])
    return x0, x1, y0, y1


# ----------------------------------------------------------------------------
# 范围 / 刻度 / 比例尺
# ----------------------------------------------------------------------------
def auto_extent(cfg, shapes):
    """按省面包络 + 留白，向外对齐到 snap。返回 (lon0, lon1, lat0, lat1)。"""
    lay = cfg["layout"]
    if lay.get("extent"):
        e = [float(v) for v in lay["extent"]]
        return tuple(e)
    x0, x1, y0, y1 = bbox_of(shapes)
    ratio = float(lay.get("extent_pad", 0.02))
    pad = min(max(ratio * max(x1 - x0, y1 - y0), 0.08), 1.2)
    snap = float(lay.get("snap", 0.1))
    lon0 = math.floor((x0 - pad) / snap) * snap
    lon1 = math.ceil((x1 + pad) / snap) * snap
    lat0 = math.floor((y0 - pad) / snap) * snap
    lat1 = math.ceil((y1 + pad) / snap) * snap
    return round(lon0, 4), round(lon1, 4), round(lat0, 4), round(lat1, 4)


_TICK_STEPS = [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10, 15, 20, 30]


def nice_ticks(lo, hi):
    """在 2.5~6 个刻度之间选一个"整"间隔，返回 (ticks, step)。"""
    span = hi - lo
    step = _TICK_STEPS[-1]
    for s in _TICK_STEPS:
        n = span / s
        if 2.5 <= n <= 6.0:
            step = s
            break
    start = math.ceil(lo / step - 1e-9) * step
    ticks = []
    v = start
    while v <= hi + 1e-9:
        ticks.append(round(v, 6))
        v += step
    if len(ticks) < 2:
        mid = (lo + hi) / 2.0
        ticks = [round(mid - step / 2, 6), round(mid + step / 2, 6)]
    return ticks, step


def fmt_deg(v):
    """100 -> '100'，102.5 -> '102.5'"""
    return ("%d" % v) if abs(v - round(v)) < 1e-6 else ("%g" % round(v, 2))


def auto_scalebar_km(extent, cfg):
    """让 0—2seg 占图幅宽度的 18%~45%，从候选里挑一个整值。"""
    if cfg["layout"].get("scalebar_km"):
        return float(cfg["layout"]["scalebar_km"])
    lon0, lon1, lat0, lat1 = extent
    km_w = (lon1 - lon0) * 111.32 * math.cos(math.radians((lat0 + lat1) / 2.0))
    for c in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000):
        f = 2.0 * c / km_w
        if 0.18 <= f <= 0.45:
            return float(c)
    best = min((10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000),
               key=lambda c: abs(2.0 * c / km_w - 0.30))
    return float(best)


# ----------------------------------------------------------------------------
# 省名标注：自动锚点 + 避让
# ----------------------------------------------------------------------------
def _ring_at_frac(ring, n=400):
    if len(ring) <= n:
        return ring
    return ring[np.linspace(0, len(ring) - 1, n).astype(int)]


def label_anchor(rings):
    """在最大环内部找"最宽敞"的点（到边界距离最大），避免落在狭长尖角。"""
    from matplotlib.path import Path
    rings = sorted(rings, key=poly_area, reverse=True)
    main = rings[0]
    if len(main) < 3:
        return float(np.mean(main[:, 0])), float(np.mean(main[:, 1]))
    xs, ys = main[:, 0], main[:, 1]
    x0, x1 = xs.min(), xs.max()
    y0, y1 = ys.min(), ys.max()
    gx = np.linspace(x0, x1, 64)
    gy = np.linspace(y0, y1, 64)
    Xg, Yg = np.meshgrid(gx, gy)
    pts = np.column_stack([Xg.ravel(), Yg.ravel()])
    inside = Path(main).contains_points(pts)
    if not inside.any():
        return float(xs.mean()), float(ys.mean())
    cand = pts[inside]
    ref = _ring_at_frac(main)
    best_d = np.zeros(len(cand))
    for k in range(0, len(cand), 400):
        blk = cand[k:k + 400]
        d = np.hypot(blk[:, None, 0] - ref[None, :, 0],
                     blk[:, None, 1] - ref[None, :, 1]).min(axis=1)
        best_d[k:k + 400] = d
    p = cand[int(np.argmax(best_d))]
    return float(p[0]), float(p[1])


def auto_labels(cfg, prov_feats, extent):
    """prov_feats: {shp_name: {"en":..., "rings":[...]}} -> {"English": (lon, lat)}"""
    anchors = {}
    rings_of = {}
    for name, info in prov_feats.items():
        anchors[info["en"]] = label_anchor(info["rings"])
        rings_of[info["en"]] = info["rings"]

    lon0, lon1, lat0, lat1 = extent
    fig_w = cfg["size"]["b"][0]
    ax_frac = 0.893                      # subplots_adjust 后绘图区占画布宽度
    fs = cfg["layout"]["label_fontsize"]
    char_deg = (0.55 * fs / 72.0) / (fig_w * ax_frac) * (lon1 - lon0)
    cs = math.cos(math.radians((lat0 + lat1) / 2.0))

    names = list(anchors)
    for _ in range(60):
        moved = False
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = anchors[names[i]], anchors[names[j]]
                need = 0.55 * char_deg * (len(names[i]) + len(names[j])) * 0.5 + 0.15
                dx = (a[0] - b[0]) * cs
                dy = a[1] - b[1]
                d = math.hypot(dx, dy)
                if d >= need:
                    continue
                if d < 1e-6:
                    ux, uy = 1.0, 0.0
                else:
                    ux, uy = dx / d, dy / d
                push = (need - d) / 2.0 + 0.02
                for sign, key in ((1.0, names[i]), (-1.0, names[j])):
                    lon = anchors[key][0] + sign * ux * push / cs
                    lat = anchors[key][1] + sign * uy * push
                    if _inside_rings(lon, lat, rings_of[key]):
                        anchors[key] = (lon, lat)
                        moved = True
        if not moved:
            break
    return anchors


def resolve_labels(cfg, prov_feats, extent):
    """配置给了 labels 就用配置；否则自动定位。

    prov_feats: [(record_dict, shape), ...]（study_prov.shp）
    """
    given = cfg["study"].get("labels") or {}
    if given:
        return {str(k): (float(v[0]), float(v[1])) for k, v in given.items()}
    if not cfg["layout"].get("label_autoplace", True):
        return {}
    info = {}
    for rec, sh in prov_feats:
        nm = str(rec.get("name", ""))
        en = str(rec.get("en") or nm)
        info[nm] = {"en": en, "rings": list(shp_rings(sh, min_pts=3))}
    print("[标注] 自动定位 %d 个省名" % len(info), flush=True)
    return auto_labels(cfg, info, extent)


def _inside_rings(lon, lat, rings):
    from matplotlib.path import Path
    for r in rings:
        if len(r) >= 3 and Path(r).contains_point((lon, lat)):
            return True
    return False


# ----------------------------------------------------------------------------
# 版式配件
# ----------------------------------------------------------------------------
def apply_font(cfg):
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = cfg["style"]["font"]
    plt.rcParams["axes.unicode_minus"] = False
    # 关掉路径简化：省界环上千点，简化会抽稀细小弯折（海岸线、岛礁同理），
    # 关掉后线形忠实于原始 shp。代价是渲染稍慢，可接受。
    plt.rcParams["path.simplify"] = False


def setup_frame(ax, extent, cfg, ticks=True):
    from matplotlib.ticker import FuncFormatter
    lon0, lon1, lat0, lat1 = extent
    ax.set_xlim(lon0, lon1)
    ax.set_ylim(lat0, lat1)
    ax.set_aspect("equal")
    xt, _ = nice_ticks(lon0, lon1)
    yt, _ = nice_ticks(lat0, lat1)
    if ticks:
        ax.set_xticks(xt)
        ax.set_yticks(yt)
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, p: "%s°E" % fmt_deg(v)))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, p: "%s°N" % fmt_deg(v)))
        ax.tick_params(labelsize=7.5, length=2.6, width=0.6, pad=2.2,
                       top=True, right=True, labeltop=True, labelright=True)
        for s in ax.spines.values():
            s.set_linewidth(0.8)
    if cfg["layout"].get("grid", True):
        for gx in xt:
            ax.axvline(gx, color="0.58", lw=0.4, ls=(0, (4, 3)), zorder=6, alpha=0.65)
        for gy in yt:
            ax.axhline(gy, color="0.58", lw=0.4, ls=(0, (4, 3)), zorder=6, alpha=0.65)
    if cfg["layout"].get("north", True):
        draw_north(ax, extent)
    return xt, yt


def draw_north(ax, extent):
    lon0, lon1, lat0, lat1 = extent
    sx = lon1 - lon0
    sy = lat1 - lat0
    x = lon0 + 0.954 * sx
    y0 = lat0 + 0.855 * sy
    y1 = lat0 + 0.940 * sy
    ax.annotate("", xy=(x, y1), xytext=(x, y0),
                arrowprops=dict(arrowstyle="-|>,head_width=0.30,head_length=0.78",
                                color="k", lw=1.0), zorder=12)
    ax.text(x, y1 + 0.012 * sy, "N", ha="center", va="bottom",
            fontsize=8, fontweight="bold", zorder=12)


def _coverage(mask, extent, x0, y0, w, h):
    """矩形（数据坐标）落在 mask=True 区域的比例。"""
    lon0, lon1, lat0, lat1 = extent
    H, W = mask.shape
    c0 = max(0, int((x0 - lon0) / (lon1 - lon0) * W))
    c1 = min(W, int((x0 + w - lon0) / (lon1 - lon0) * W))
    r0 = max(0, int((lat1 - (y0 + h)) / (lat1 - lat0) * H))
    r1 = min(H, int((lat1 - y0) / (lat1 - lat0) * H))
    sub = mask[r0:r1, c0:c1]
    return float(sub.mean()) if sub.size else 0.0


def _rects_overlap(a, b, pad=0.0):
    return not (a[0] + a[2] + pad <= b[0] or b[0] + b[2] + pad <= a[0]
                or a[1] + a[3] + pad <= b[1] or b[1] + b[3] + pad <= a[1])


def place_bar(mask, mask_extent, extent, w_frac, h_frac, default=(0.5, 0.036),
              avoid=None, margin=0.020, y_min=0.024, y_max=0.900,
              y_fix=None):
    """给比例尺挑一个不压研究区、也不压其它插图元素的位置。

    y_fix 给了就固定在这个高度、只搜横向位置——用于让比例尺条块与图例底边
    共用一条基线（两者底边齐平），此时 y_min / y_max 失效。
    返回 (cx, y, cov)：cx/y 为 axes 分数坐标，cov 为该处落到研究区的比例。
    没有掩膜时直接用默认位置。
    """
    if mask is None or mask_extent is None:
        return default[0], (default[1] if y_fix is None else y_fix), None
    if y_fix is not None:
        y_min = y_max = float(y_fix)
    lon0, lon1, lat0, lat1 = extent
    sx, sy = lon1 - lon0, lat1 - lat0
    bw = min(w_frac, 1.0 - 2.0 * margin)
    x_min = margin + bw / 2.0
    x_max = 1.0 - margin - bw / 2.0

    def score(cx, y):
        x0 = lon0 + (cx - bw / 2.0) * sx
        y0 = lat0 + y * sy
        cov = _coverage(mask, mask_extent, x0, y0, bw * sx, h_frac * sy)
        pen = 0.0
        for r in (avoid or []):
            if _rects_overlap([cx - bw / 2.0, y, bw, h_frac], r, pad=0.012):
                pen += 2.0
        d = math.hypot(cx - default[0], (y - default[1]) * 1.6)
        return cov + pen + 0.10 * d, cov

    best = None
    y = y_min
    while y <= y_max + 1e-9:
        cx = x_min
        while cx <= x_max + 1e-9:
            s, c = score(cx, y)
            if best is None or s < best[0]:
                best = (s, cx, y, c)
            cx += 0.01
        y += 0.02
    _s, cx, y, cov = best
    if y_fix is None and (abs(cx - default[0]) > 0.015 or abs(y - default[1]) > 0.012):
        print("[比例尺] 默认位置压到研究区，改到 (x %.2f, y %.3f)，覆盖率 %.0f%%"
              % (cx, y, 100 * cov), flush=True)
    return cx, y, cov


def draw_scalebar(ax, extent, km, fontsize=8.0, mask=None, mask_extent=None,
                  avoid=None, default=(0.5, 0.036), y_fix=None):
    """比例尺：自动避开研究区与其它插图元素（色带、图例）。

    条块与数字都用白色描边，压在浅色地形上也读得清，不再用白底方块遮地图。
    描边只给整条条块描一次：若按段各描一遍，接缝处两段的白边会互相吃掉，
    看起来比例尺从中间断成两截、还没有共用分隔线。
    """
    import matplotlib.patheffects as pe
    from matplotlib.patches import Rectangle
    lon0, lon1, lat0, lat1 = extent
    sx = lon1 - lon0
    sy = lat1 - lat0
    kpd = 111.32 * math.cos(math.radians((lat0 + lat1) / 2.0))
    seg = km / kpd
    bar_w = 2.0 * seg / sx
    cx, yfrac, cov = place_bar(mask, mask_extent, extent, bar_w + 0.055, 0.0167 + 0.048,
                               default=default, avoid=avoid, y_fix=y_fix)
    x0 = lon0 + (cx - bar_w / 2.0) * sx
    y = lat0 + yfrac * sy
    h = 0.0167 * sy
    if cov is not None and cov > 0.18:      # 真的找不到空地：半透明白底，仍能看见地形
        ax.add_patch(Rectangle((x0 - 0.010 * sx, y - 0.010 * sy),
                               2 * seg + 0.058 * sx, h + 0.064 * sy,
                               facecolor="white", alpha=0.80, edgecolor="none",
                               zorder=10))
    halo = [pe.withStroke(linewidth=1.8, foreground="white")]
    # 1) 整条一次描白边（只描外轮廓，两段内部不受影响）
    ax.add_patch(Rectangle((x0, y), 2 * seg, h, facecolor="none", edgecolor="white",
                           lw=3.6, joinstyle="miter", zorder=11))
    # 2) 一条完整的外框 + 前半段黑填充 + 一条显式中线：
    #    不能靠"两段各自的边框"当分隔线——两者都只有 0.5 pt，叠在同一像素上会被
    #    抗锯齿吃掉，缩到屏幕尺寸就变成一道白缝，看着像比例尺从中间断开了。
    lb = 0.75
    ax.add_patch(Rectangle((x0, y), 2 * seg, h, facecolor="white", edgecolor="k",
                           lw=lb, joinstyle="miter", zorder=12))
    ax.add_patch(Rectangle((x0, y), seg, h, facecolor="k", edgecolor="none",
                           joinstyle="miter", zorder=12.1))
    ax.plot([x0 + seg, x0 + seg], [y, y + h], color="k", lw=lb,
            solid_capstyle="butt", zorder=12.2)
    for i, lab in enumerate(["0", fmt_deg(km), fmt_deg(2 * km)]):
        ax.text(x0 + i * seg, y + 0.021 * sy, lab, ha="center", va="bottom",
                fontsize=fontsize, zorder=13, path_effects=halo)
    ax.text(x0 + 2 * seg + 0.014 * sx, y + 0.001 * sy, "km",
            ha="left", va="bottom", fontsize=fontsize, zorder=13, path_effects=halo)


def legend_rect(ax, leg):
    """图例在图轴分数坐标下的外框 [x0, y0, w, h]。"""
    fig = ax.figure
    fig.canvas.draw()
    bb = leg.get_window_extent(fig.canvas.get_renderer())
    inv = ax.transAxes.inverted()
    (x0, y0), (x1, y1) = inv.transform([[bb.x0, bb.y0], [bb.x1, bb.y1]])
    return [x0, y0, x1 - x0, y1 - y0]


def anchor_legend_baseline(ax, leg, y0=0.018, right=0.976):
    """图例锚在右下角：底边压在 y0，右端留 2.4%。横排、竖排都用它。

    y0 与比例尺条块底边共用一条基线，两者底边齐平（比例尺数字在条块之上，
    所以条块底边就是比例尺整块的最下缘）。竖排若改用 place_legend 的搜索逻辑，
    底边会随之上移、与比例尺失去对齐，所以 auto 模式下竖排也锚在基线上。
    """
    leg.set_bbox_to_anchor((right, y0), transform=ax.transAxes)
    return leg


def anchor_legend_h(ax, leg, y0=0.018, right=0.975):
    """旧名，等价于 anchor_legend_baseline，保留以免外部脚本失效。"""
    return anchor_legend_baseline(ax, leg, y0=y0, right=right)


def legend_size_in(leg):
    """图例外框尺寸（英寸）。只取决于字号与排布，与坐标范围无关。"""
    fig = leg.axes.figure
    fig.canvas.draw()
    bb = leg.get_window_extent(fig.canvas.get_renderer())
    return bb.width / fig.dpi, bb.height / fig.dpi


def axes_size_in(fig_w, fig_h, aspect, span=(0.080, 0.955), hspan=(0.062, 0.955)):
    """set_aspect("equal") 之后坐标轴的真实尺寸（英寸）。

    轴框先按 subplots_adjust 取尺寸，再等比缩放：哪条边富余就缩哪条。
    """
    bw = (hspan[1] - hspan[0]) * fig_w
    bh = (span[1] - span[0]) * fig_h
    if bw / bh > aspect:
        bw = bh * aspect
    else:
        bh = bw / aspect
    return bw, bh


def extend_south_for_band(extent, prov_shapes, leg_h_in, fig_w, fig_h,
                          y0=0.014, gap_deg=0.16,
                          span=(0.080, 0.955), hspan=(0.062, 0.955)):
    """底部横排图例放不下时，向南加高空白带，直到图例顶边落在最南陆地以南。

    图例高度换算成轴分数要用轴的英寸高度，而轴高又随纬度范围变化
    （aspet 等比，宽度受限），所以迭代几次求不动点。
    y0 是图例底边距图框的高度（轴分数），gap_deg 是图例顶边与陆地之间要留的纬度间隔。
    """
    lon0, lon1, lat0, lat1 = extent
    m = coarse_mask(prov_shapes, extent)
    rows = np.where(m.any(axis=1))[0]
    if rows.size == 0:
        return extent
    lat_s = lat1 - (rows.max() + 1.0) / m.shape[0] * (lat1 - lat0)   # 最南陆地点
    L = lat0
    for _ in range(4):
        R = lat1 - L
        _bw, bh = axes_size_in(fig_w, fig_h, (lon1 - lon0) / max(R, 1e-6),
                               span=span, hspan=hspan)
        f = y0 + leg_h_in / bh
        if f >= 0.95:
            break
        L = (lat_s - gap_deg - f * lat1) / (1.0 - f)
    L = min(L, lat0)
    if lat0 - L < 0.05:
        return extent
    if lat0 - L > 0.18 * (lat1 - lat0):
        L = lat0 - 0.18 * (lat1 - lat0)
    snap = 0.1
    L = math.floor(L / snap) * snap
    print("[范围] 底部为图例加高空白带，纬度下限 %.2f → %.2f" % (lat0, L), flush=True)
    return (lon0, lon1, L, lat1)


def auto_legend_orient(w_in, h_in, v_factory, mask, extent, aspect,
                       y0=0.018, right=0.976, pad=0.020,
                       span=(0.080, 0.955), hspan=(0.062, 0.955),
                       raw_max=0.005, pad_max=0.030, tag=""):
    """竖排放得下且不压研究区就返回 "v"，否则 "h"。

    v_factory(ax) -> 竖排图例。图例尺寸只取决于字号与排布，与坐标范围无关，
    所以用一块同尺寸的探测画布量一次；换算成轴分数要用坐标轴的英寸尺寸，
    而它受纵横比与 subplots_adjust 影响，因此 span/hspan 要跟正式图一致。

    判定分两档：框本身压地 raw 与"外扩 2% 安全间隙"后的压地 wide。
    两档同时达标才算"放得下、不遮挡"——只看 raw 的话，青海那种框角正好骑
    在图斑边界上的位置会以 1.3% 蒙混过关。
    """
    import matplotlib.pyplot as plt
    probe, pax = plt.subplots(figsize=(w_in, h_in), dpi=100)
    leg = v_factory(pax)
    lw_in, lh_in = legend_size_in(leg)
    plt.close(probe)
    ax_w, ax_h = axes_size_in(w_in, h_in, aspect, span=span, hspan=hspan)
    bw, bh = lw_in / ax_w, lh_in / ax_h
    x0 = right - bw
    if x0 < 0.012 or bh > 0.95 - y0:
        print("[图例] 竖排超出图框（宽 %.2f、高 %.2f 轴分数），转横排" % (bw, bh),
              flush=True)
        return "h", 1.0
    lon0, lon1, lat0, lat1 = extent
    sx, sy = lon1 - lon0, lat1 - lat0

    def cov(r):
        return _coverage(mask, extent, lon0 + r[0] * sx, lat0 + r[1] * sy,
                         r[2] * sx, r[3] * sy)

    raw = cov([x0, y0, bw, bh])
    wide = cov([x0 - pad, y0, bw + 2.0 * pad, bh + 1.5 * pad])
    ok = raw <= raw_max and wide <= pad_max
    print("[图例%s] 竖排候选：%.2f×%.2f 轴分数 @(%.2f, %.3f)，压地 %.1f%%、"
          "外扩2%% 后 %.1f%% → %s"
          % (tag, bw, bh, x0, y0, 100 * raw, 100 * wide,
             "用竖排" if ok else "判不过，转横排"), flush=True)
    return ("v" if ok else "h"), raw


def place_legend(ax, leg, anchor=(0.978, 0.024), mask=None, mask_extent=None,
                 extent=None, max_cov=0.35, step=0.045, tries=5):
    """给图例留出与图框的边距；若压到研究区则逐级上移。

    anchor 是 loc 指定的那个角在图轴上的位置（默认右下角），
    0.978/0.024 相当于右、下各留约 2% 边距。
    """
    ax_anchor = anchor
    leg.set_bbox_to_anchor(ax_anchor, transform=ax.transAxes)
    if mask is None or mask_extent is None or extent is None:
        return leg
    lon0, lon1, lat0, lat1 = extent
    for _ in range(tries):
        r = legend_rect(ax, leg)
        cov = _coverage(mask, mask_extent,
                        lon0 + r[0] * (lon1 - lon0), lat0 + r[1] * (lat1 - lat0),
                        r[2] * (lon1 - lon0), r[3] * (lat1 - lat0))
        if cov <= max_cov:
            return leg
        y = min(ax_anchor[1] + step, 0.965 - r[3])
        if y <= ax_anchor[1] + 1e-6:
            break
        ax_anchor = (ax_anchor[0], y)
        leg.set_bbox_to_anchor(ax_anchor, transform=ax.transAxes)
        print("[图例] 压到研究区（%.0f%%），上移到 y=%.3f" % (100 * cov, y), flush=True)
    return leg


def draw_city_lines(ax, feats, color="white", lw=0.42, alpha=0.9, zorder=7.5,
                    casing=None):
    """地级单元界线：白色、比省界细一档，压在彩色底图上。

    casing=(颜色, 线宽) 时先铺一层衬线再压主线——地类图里深绿和浅黄同时存在，
    纯白线在浅黄耕地上会消失，垫一层细暗衬线两边才都读得清。
    """
    rings = [seg for _, sh in feats for seg in shp_rings(sh)]
    if casing:
        c_col, c_lw = casing
        for seg in rings:
            ax.plot(seg[:, 0], seg[:, 1], "-", color=c_col, lw=c_lw, alpha=alpha,
                    solid_capstyle="round", zorder=zorder)
    for seg in rings:
        ax.plot(seg[:, 0], seg[:, 1], "-", color=color, lw=lw, alpha=alpha,
                solid_capstyle="round", zorder=zorder + 0.01)


def draw_province_lines(ax, feats, color="k", lw=0.8, zorder=8):
    for _, sh in feats:
        for seg in shp_rings(sh):
            ax.plot(seg[:, 0], seg[:, 1], "-", color=color, lw=lw,
                    solid_capstyle="round", zorder=zorder)


def draw_labels(ax, labels, cfg):
    import matplotlib.patheffects as pe
    for nm, xy in labels.items():
        ax.text(float(xy[0]), float(xy[1]), nm, ha="center", va="center",
                fontsize=cfg["layout"]["label_fontsize"], color="k", zorder=9,
                path_effects=[pe.withStroke(linewidth=2.8, foreground="white")])


def add_title(fig, text, y=0.975, x=0.046):
    if text:
        fig.text(x, y, text, fontsize=12.5, va="bottom")


def place_cbar_block(mask, mask_extent, size=(0.030, 0.215),
                     text_pad=(0.024, 0.042, 0.072, 0.050),
                     margin=0.055, step=(0.01, 0.02)):
    """在图框内为色带整块（色带 + 刻度数字 + DEM/High/Low 文字）搜位置。

    text_pad = (左, 右, 上, 下)：色带矩形之外被文字占掉的宽度（axes 分数）。
    约束：整块四周离图框至少 margin（默认 5.5%，约 6~7 mm）。

    评分分两级——只看色带条会误判：条落在空白里但右侧那排刻度数字压在
    省界线上，旧版仍报"压地 0%"。所以：
      1) 先从色带条压地最少（±0.5%）的候选里挑；
      2) 再取整块（含刻度与上下文字）压地最少的；
      3) 最后取最靠右下角的。
    返回 (pos, core, block)：pos = [x0, y0, w, h]，core = 色带条压地比例
    （决定要不要垫白底衬板），block = 含刻度与文字的整块压地比例
    （调用方据此判断"这个研究区根本放不下竖版色带"，改用水平色带）。
    """
    lon0, lon1, lat0, lat1 = mask_extent
    sx, sy = lon1 - lon0, lat1 - lat0
    bw, bh = size
    pl, pr, pt, pb = text_pad
    x_lo, x_hi = margin + pl, 1.0 - margin - pr - bw
    y_lo, y_hi = margin + pb, 1.0 - margin - pt - bh
    if x_lo > x_hi:          # 图幅太窄，退回单点
        x_lo = x_hi = max(0.02, min(0.90, 1.0 - margin - pr - bw))
    if y_lo > y_hi:
        y_lo = y_hi = max(0.02, min(0.35, 1.0 - margin - pt - bh))

    cells = []
    y = y_lo
    while y <= y_hi + 1e-9:
        x = x_lo
        while x <= x_hi + 1e-9:
            core = _coverage(mask, mask_extent, lon0 + x * sx, lat0 + y * sy,
                             bw * sx, bh * sy)
            block = _coverage(mask, mask_extent, lon0 + (x - pl) * sx,
                              lat0 + (y - pb) * sy,
                              (bw + pl + pr) * sx, (bh + pt + pb) * sy)
            cells.append((core, block, x, y))
            x += step[0]
        y += step[1]

    cmin = min(c[0] for c in cells)
    cand = [c for c in cells if c[0] <= cmin + 0.005]
    bmin = min(c[1] for c in cand)
    ok = [c for c in cand if c[1] <= bmin + 0.02]
    core, block, x, y = min(ok, key=lambda c: math.hypot(x_hi - c[2], (c[3] - y_lo) * 1.4))

    if core > 0.02:
        print("[色带] 图内最空处仍压研究区 %.0f%%（条）/ %.0f%%（整块），垫白底"
              % (100 * core, 100 * block), flush=True)
    else:
        print("[色带] 框内最优位置 (%.3f, %.3f)，压地 %.0f%%（条）/ %.0f%%（整块）"
              % (x, y, 100 * core, 100 * block), flush=True)
    return [x, y, bw, bh], core, block


# ----------------------------------------------------------------------------
# 栅格
# ----------------------------------------------------------------------------
def load_npz(path):
    z = np.load(path)
    return z["arr"], tuple(float(v) for v in z["extent"])


def rasterize_mask(shapes, extent, shape_hw):
    """把 (lon,lat) 多边形栅格化成布尔掩膜，行序自北向南。"""
    from PIL import Image, ImageDraw
    H, W = shape_hw
    lon0, lon1, lat0, lat1 = extent
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    sx = W / (lon1 - lon0)
    sy = H / (lat1 - lat0)
    for sh in shapes:
        for ring in shp_rings(sh, min_pts=3):
            pts = [((x - lon0) * sx, (lat1 - y) * sy) for x, y in ring]
            if len(pts) >= 3:
                d.polygon(pts, fill=255)
    return np.array(img) > 0


def coarse_mask(prov_shapes, extent, rows=240):
    """低分辨率掩膜，仅用于判断比例尺/色带下面是不是陆地。"""
    lon0, lon1, lat0, lat1 = extent
    cols = max(8, int(round(rows * (lon1 - lon0) / max(lat1 - lat0, 1e-6))))
    return rasterize_mask(prov_shapes, extent, (rows, cols))


def ensure_arcpy():
    try:
        import arcpy  # noqa: F401
        return arcpy
    except Exception:
        return None
