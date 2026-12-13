# -*- coding: utf-8 -*-
"""s1_fig_a.py —— 图 a：竖版中国地图定位图

整幅以 Albers 等积圆锥投影绘制：省级面（含台湾、海南、南海诸岛岛礁）、
国界、海岸线、完整十段线、一级河流、首都五角星，研究区外轮廓用主题色加粗高亮。
范围按投影包络自动算，不设南海诸岛小框，因此全图只有一个比例尺。

数据：优先用 GS(2025)5996（`paths.china_shp_dir`，含 省/国界/海岸线/十段线），
缺省时回退到 GS(2024)0650 的老路径。
"""
import argparse
import glob
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon as MplPoly, Rectangle  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figkit as K  # noqa: E402

# 配色：白底省份 + 三档线条（省界最淡、海岸线中蓝灰、国界最深）+ 一点红（首都）
C_PROV = "#cfcfcf"         # 省界（细、淡，退到背景）
C_COAST = "#54707f"        # 海岸线（蓝灰，与陆地上的省界明确区分）
C_NATION = "#333333"       # 国界（最深）
C_ISLET = "#4d4d4d"        # 岛礁轮廓（比省界深两档，礁石不消失）
C_NINE = "#3f3f3f"         # 十段线
C_RIVER = "#8fbcda"        # 一级河流
C_CAPITAL = "#b22222"      # 首都五角星


def _area_km2(ring):
    """投影后的多边形面积（km²，Albers 等积，面积可信）。"""
    x, y = ring[:, 0], ring[:, 1]
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2.0 / 1e6


def _star(cx, cy, r, rot=np.pi / 2):
    """五角星顶点（数据坐标），r 为外接圆半径。"""
    a = np.linspace(0, 2 * np.pi, 11)[:-1] + rot
    rad = np.where(np.arange(10) % 2 == 0, r, r * 0.382)
    return np.c_[cx + rad * np.cos(a), cy + rad * np.sin(a)]


def load_china(cfg):
    """读取全国面/线数据，返回 (prov_feats, nation, coast, nine, src)。

    中国地图以 GS(2025)5996 为准（`paths.china_shp_dir`），不再回退到 0650：
    这份数据自带 省界 / 国界 / 海岸线 / 十段线，出自同一套国标，接缝不会错位。
    注意它的 `十段线.shp` 是 10 条约 1.1° 的独立笔画，每条笔画的首尾各带一小圈
    加密点（看起来像"跳点"），**不能按跳点切段**，否则笔画会被切成几个 3 km
    的小环、十段线全消失。
    """
    d = cfg["paths"].get("china_shp_dir") or ""
    if not d or not os.path.isdir(d):
        raise SystemExit("缺少 paths.china_shp_dir（GS(2025)5996 目录）：%s" % d)

    def p(n):
        return os.path.join(d, n)

    prov = p("china5996（省）.shp")
    for need in (prov, p("国界.shp"), p("海岸线.shp"), p("十段线.shp")):
        if not os.path.exists(need):
            raise SystemExit("GS(2025)5996 缺少文件：%s" % need)
    return (K.read_shp(prov), K.read_shp(p("国界.shp")),
            K.read_shp(p("海岸线.shp")), K.read_shp(p("十段线.shp")),
            "GS(2025)5996")


def load_rivers(cfg, extent=None):
    """一级河流（线）。shp 路径允许写成不带扩展名的前缀。"""
    path = cfg["paths"].get("river_shp") or ""
    if not path:
        return []
    if not os.path.exists(path) and not os.path.exists(path + ".shp"):
        return []
    out = []
    for _rec, sh in K.read_shp(path):
        for seg in K.shp_rings(sh):
            if len(seg) < 2:
                continue
            if extent is not None:
                lon0, lon1, lat0, lat1 = extent
                if sh.bbox[2] < lon0 or sh.bbox[0] > lon1 or sh.bbox[3] < lat0 or sh.bbox[1] > lat1:
                    continue
            out.append(seg)
    print("[河流] 一级河流 %d 段" % len(out), flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = K.load_config(args.config)
    K.apply_font(cfg)
    wd = K.work_dir(cfg)
    study_name = cfg["study"]["name"]
    study_color = cfg["style"]["study_color"]
    cm = cfg["china_map"]

    study_shp = os.path.join(wd, "study_prov.shp")
    if not os.path.exists(study_shp):
        raise SystemExit("缺少 %s，请先跑 s0_prepare.py" % study_shp)

    alb = K.Albers()
    prov_feats, nation, coast, nine, src = load_china(cfg)
    print("底图数据 %s：面 %d、国界 %d、海岸线 %d、十段线 %d"
          % (src, len(prov_feats), len(nation), len(coast), len(nine)), flush=True)
    if not nine:
        raise SystemExit("缺少十段线数据，图 a 不允许漏绘")

    rivers = load_rivers(cfg) if cm.get("rivers", True) else []

    # ---------- 版图投影包络（自动） ----------
    xs, ys = [], []
    for _rec, sh in prov_feats:
        for ring in K.shp_rings(sh, min_pts=3):
            xy = alb.project_ring(ring)
            xs.append(xy[:, 0]); ys.append(xy[:, 1])
    for group in (nine, coast):
        for _rec, sh in group:
            for ring in K.shp_rings(sh):
                xy = alb.project_ring(ring)
                xs.append(xy[:, 0]); ys.append(xy[:, 1])
    X0, X1 = float(np.min(np.concatenate(xs))), float(np.max(np.concatenate(xs)))
    Y0, Y1 = float(np.min(np.concatenate(ys))), float(np.max(np.concatenate(ys)))
    PADX = 0.020 * (X1 - X0)
    PADY = 0.020 * (Y1 - Y0)
    XL0, XL1, YL0, YL1 = X0 - PADX, X1 + PADX, Y0 - PADY, Y1 + PADY
    aspect = (YL1 - YL0) / (XL1 - XL0)

    fig_w = float(cfg["size"]["a"])
    fig_h = fig_w * aspect * 0.968 / 0.930
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=int(cfg["dpi"]["a"]))
    fig.subplots_adjust(left=0.016, right=0.984, top=0.944, bottom=0.014)
    ax.set_xlim(XL0, XL1)
    ax.set_ylim(YL0, YL1)
    ax.set_aspect("equal")
    ax.axis("off")

    # ---------- 省级面：全部按真实边界绘制（小岛礁不再改画圆点） ----------
    islet_km2 = float(cm.get("islet_km2", 2000.0))
    islet_lw = float(cm.get("islet_lw", 0.50))
    n_islet = 0
    for _rec, sh in prov_feats:
        for seg in K.shp_rings(sh):
            xy = alb.project_ring(seg)
            small = _area_km2(xy) < islet_km2
            # 岛礁严格按数据边界画多边形、只把轮廓加深，不画圆点、不做人工放大。
            # 面积不足 1 px 的礁石自然显示为 1~2 px 的小轮廓，这是图幅比例决定的，
            # 不能靠加粗线或用点符号去"补"——那会让整片南海变成一串珠子。
            if small:
                n_islet += 1
            ax.add_patch(MplPoly(xy, closed=True, facecolor="white",
                                 edgecolor=C_ISLET if small else C_PROV,
                                 linewidth=islet_lw if small else 0.30,
                                 joinstyle="round", zorder=3 if small else 2))
    print("[岛礁] %d 个部件（面积 < %.0f km²）按数据边界绘制、轮廓加深"
          % (n_islet, islet_km2), flush=True)

    # ---------- 一级河流 ----------
    if rivers:
        for seg in rivers:
            xy = alb.project_ring(seg)
            ax.plot(xy[:, 0], xy[:, 1], "-", color=C_RIVER, lw=0.32, alpha=0.95,
                    solid_capstyle="round", zorder=3.2)

    # ---------- 国界 / 海岸线（湖蓝灰海岸线与深灰国界分开） ----------
    for group, col, lw in ((nation, C_NATION, 0.80), (coast, C_COAST, 0.62)):
        for _rec, sh in group:
            for seg in K.shp_rings(sh):
                xy = alb.project_ring(seg)
                ax.plot(xy[:, 0], xy[:, 1], "-", color=col, lw=lw,
                        solid_capstyle="round", solid_joinstyle="round", zorder=3.5)

    # ---------- 省界（比海岸线更淡；zorder 压在海岸线之下，
    #            否则沿海省的外环会把蓝灰海岸线整条盖掉） ----------
    for _rec, sh in prov_feats:
        for seg in K.shp_rings(sh):
            xy = alb.project_ring(seg)
            if _area_km2(xy) < islet_km2:
                continue
            ax.plot(xy[:, 0], xy[:, 1], "-", color=C_PROV, lw=0.28,
                    solid_capstyle="round", zorder=3.4)

    # ---------- 研究区外轮廓 ----------
    study_feats = K.read_shp(study_shp)
    for _rec, sh in study_feats:
        for seg in K.shp_rings(sh):
            xy = alb.project_ring(seg)
            ax.plot(xy[:, 0], xy[:, 1], "-", color=study_color, lw=0.80,
                    solid_capstyle="round", solid_joinstyle="round", zorder=5)

    # ---------- 十段线 ----------
    n_dash = 0
    for _rec, sh in nine:
        for seg in K.shp_rings(sh):
            xy = alb.project_ring(seg)
            ax.plot(xy[:, 0], xy[:, 1], "-", color=C_NINE, lw=0.95,
                    solid_capstyle="round", zorder=6)
            n_dash += 1
    print("[十段线] %d 段" % n_dash, flush=True)

    # ---------- 首都：五角星（带白底，压在国界上也看得清） ----------
    cap = cm.get("capital") or [116.3683, 39.9151]
    if cap:
        px, py = alb(float(cap[0]), float(cap[1]))
        cx, cy = float(px[0]), float(py[0])
        r = float(cm.get("star_frac", 0.016)) * (XL1 - XL0)
        ax.add_patch(MplPoly(_star(cx, cy, r * 1.62), closed=True, facecolor="white",
                             edgecolor="none", zorder=7.2))
        ax.add_patch(MplPoly(_star(cx, cy, r), closed=True, facecolor=C_CAPITAL,
                             edgecolor="white", linewidth=0.45,
                             joinstyle="miter", zorder=7.4))
        if cm.get("capital_label"):
            ax.annotate("Beijing", (cx, cy), xytext=(5, 4), textcoords="offset points",
                        fontsize=6.4, va="bottom", ha="left", zorder=7.6,
                        path_effects=None)

    # ---------- 图例：研究区色块 / 首都星 / 河流 ----------
    tr = ax.transAxes
    ax.add_patch(Rectangle((0.052, 0.175), 0.062, 0.024, transform=tr,
                          facecolor="none", edgecolor=study_color, linewidth=0.80,
                          zorder=16))
    ax.text(0.126, 0.187, study_name, transform=tr, fontsize=8.5,
            va="center", ha="left", zorder=16)
    if cap:
        ax.plot([0.083], [0.146], marker="*", markersize=8.4, color=C_CAPITAL,
                markeredgecolor="none", transform=tr, clip_on=False, zorder=16)
        ax.text(0.126, 0.146, "Capital", transform=tr, fontsize=8.5,
                va="center", ha="left", zorder=16)
    if rivers:
        # 图例线比图上的实际河流粗一档（实际 0.32 pt），否则缩到版面里看不见
        ax.plot([0.052, 0.114], [0.110, 0.110], "-", color=C_RIVER, lw=1.3,
                solid_capstyle="round", transform=tr, zorder=16)
        ax.text(0.126, 0.110, "River", transform=tr, fontsize=8.5,
                va="center", ha="left", zorder=16)

    # ---------- 比例尺（真实米制，按图幅宽度自动取整） ----------
    km_w = (XL1 - XL0) / 1000.0
    km = float(cfg["layout"].get("scalebar_km") or 0) or next(
        (c for c in (100, 200, 250, 500, 1000, 2000)
         if 0.18 <= 2.0 * c / km_w <= 0.45), 500)
    seg = km * 1000.0 / (XL1 - XL0)
    sb_x, sb_y, sb_h = 0.052, 0.047, 0.011
    ax.add_patch(Rectangle((sb_x, sb_y), seg, sb_h, transform=tr,
                          facecolor="black", edgecolor="black", lw=0.5, zorder=16))
    ax.add_patch(Rectangle((sb_x + seg, sb_y), seg, sb_h, transform=tr,
                          facecolor="white", edgecolor="black", lw=0.5, zorder=16))
    for i, lab in enumerate(["0", K.fmt_deg(km), "{:,}".format(int(2 * km))]):
        ax.text(sb_x + i * seg, sb_y + sb_h + 0.008, lab, transform=tr,
                ha="center", va="bottom", fontsize=6.2, zorder=16)
    ax.text(sb_x + 2 * seg + 0.016, sb_y + 0.001, "km", transform=tr,
            ha="left", va="bottom", fontsize=6.2, zorder=16)

    # ---------- 指北针 ----------
    ncx, ncy = 0.083, 0.239
    h, w = 0.026, 0.0064
    ax.add_patch(MplPoly([(ncx, ncy + h), (ncx + w * .5, ncy), (ncx, ncy - h * .72),
                          (ncx - w * .5, ncy)], closed=True, transform=tr,
                         facecolor="#3f3f3f", edgecolor="black", linewidth=0.4, zorder=16))
    ax.add_patch(MplPoly([(ncx + h * .55, ncy), (ncx, ncy + w * .55),
                          (ncx - h * .55, ncy), (ncx, ncy - w * .55)], closed=True,
                         transform=tr, facecolor="#3f3f3f", edgecolor="black",
                         linewidth=0.4, zorder=16))
    ax.text(ncx, ncy + h + 0.012, "N", transform=tr, ha="center", va="bottom",
            fontsize=6.0, zorder=16)

    # ---------- 审图号（左下角，标准地图必备） ----------
    appr = cm.get("approval_no", "")
    if appr:
        ax.text(0.052, 0.005, "Map Approval No. " + appr, transform=tr, ha="left", va="bottom",
                fontsize=5.8, color="#333333", zorder=16)

    title = cfg["titles"].get("a", "")
    if title:
        ax.text(0.030, 1.014, title, transform=tr, ha="left", va="bottom",
                fontsize=12.5, zorder=18)

    out = os.path.join(wd, "Fig_a_Location.png")
    K.save_fig(fig, out, dpi=int(cfg["dpi"]["a"]), cfg=cfg)
    print("版图 X %.0f~%.0f  Y %.0f~%.0f  ratio=%.3f" % (XL0, XL1, YL0, YL1, aspect), flush=True)
    print("saved %s  %.2f MB" % (out, os.path.getsize(out) / 1024 ** 2), flush=True)


if __name__ == "__main__":
    main()
