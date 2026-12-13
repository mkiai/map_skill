# -*- coding: utf-8 -*-
"""s3_fig_c.py —— 图 c：高程（DEM 色带 + 省界 + 省名）

色带上下限、色带刻度、比例尺、范围全部由 prep_meta.json 与配置自动决定，
不存在"照抄示例图的 6290/-76"这类写死值。
"""
import argparse
import copy
import math
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, PowerNorm  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figkit as K  # noqa: E402

CMAP_ELEV = [
    (0.00, "#1d6b35"), (0.16, "#5ea54a"), (0.34, "#b9d46a"),
    (0.52, "#f2e08b"), (0.68, "#eda44a"), (0.84, "#d6612f"), (1.00, "#9c1b1b")]


def elev_ticks(vmin, vmax):
    """色带内部刻度：从 vmin 之上最近的整档起步，间隔取 1/2/5×10^k。

    两端不标刻度——最低/最高值由 "Low : x" / "High : x" 文字给出，
    刻度若贴到色带端头会和文字抢位置。位置按 PowerNorm 的真实映射计算。
    """
    vmin, vmax = float(vmin), float(vmax)
    span = max(vmax - vmin, 1.0)
    raw = span / 5.0
    exp = 10 ** int(math.floor(math.log10(max(raw, 1.0))))
    step = exp
    for m in (1, 2, 5, 10):
        if raw <= m * exp:
            step = m * exp
            break
    start = math.ceil(vmin / step) * step
    ticks, v = [], start
    while v <= vmin + span * 0.95:
        ticks.append(int(round(v)))
        v += step

    def _pos(t):
        return ((t - vmin) / span) ** 0.45

    # 贴端头的刻度删掉（与 Low/High 文字重叠），相邻间距过小的也删
    out = []
    for t in ticks:
        p = _pos(t)
        if p < 0.07 or p > 0.93:
            continue
        if out and p - _pos(out[-1]) < 0.11:
            continue
        out.append(t)
    if not out:                       # 区间过窄时的兜底：两端各一档
        out = [int(round(vmin + span * 0.3)), int(round(vmin + span * 0.7))]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = K.load_config(args.config)
    K.apply_font(cfg)
    wd = K.work_dir(cfg)

    dem_p = os.path.join(wd, "dem.npz")
    prov_p = os.path.join(wd, "study_prov.shp")
    if not os.path.exists(dem_p):
        raise SystemExit("缺少 %s，请先跑 s0_prepare.py" % dem_p)
    if not os.path.exists(prov_p):
        raise SystemExit("缺少 %s，请先跑 s0_prepare.py" % prov_p)

    dem, npz_extent = K.load_npz(dem_p)
    dem = np.ma.masked_equal(dem, -9999)
    prov = K.read_shp(prov_p)
    meta, extent = K.meta_and_extent(cfg, [sh for _r, sh in prov])
    vmin = float(meta.get("dem_min", dem.min()))
    vmax = float(meta.get("dem_max", dem.max()))
    mask_land = ~np.ma.getmaskarray(dem)

    cmap = LinearSegmentedColormap.from_list("elev", CMAP_ELEV)
    norm = PowerNorm(gamma=0.45, vmin=vmin, vmax=vmax)

    # ---------- 先定色带形态：竖版放不下就转水平 ----------
    # 研究区占满图幅时（青海 59%），竖版色带条能塞进凹口，但右侧那排刻度
    # 数字必然压在省界线上；整块压地 >12% 就说明竖版无论放哪都会蹭线，
    # 改水平色带放到图幅底部为比例尺预留的空白带里。
    lay = cfg["layout"]
    orient = str(lay.get("cbar_orient", "auto")).lower()
    pos_man = lay.get("cbar_pos")
    use_h = orient in ("h", "horizontal")
    pos, frac, block = None, 0.0, 0.0
    if use_h:
        print("[色带] 按配置使用水平色带（底部空白带）", flush=True)
    elif pos_man:
        pos = [float(pos_man[0][0]), float(pos_man[0][1]),
               float(pos_man[0][2]), float(pos_man[0][3])]
    else:
        pos, frac, block = K.place_cbar_block(mask_land, npz_extent, (0.030, 0.215))
        if orient == "auto" and block > 0.12:
            use_h = True
            print("[色带] 竖版整块压地 %.0f%%，改水平色带置于底部空白带"
                  % (100 * block), flush=True)
    if use_h:
        # 水平色带比比例尺带更高：色带条 + 下方刻度 + 上方标题
        cfg2 = copy.deepcopy(cfg)
        cfg2["layout"]["bar_band"] = max(
            float(lay.get("bar_band", 0.088) or 0.0), 0.120)
        meta, extent = K.meta_and_extent(cfg2, [sh for _r, sh in prov])
        print("[范围] 水平色带版：纬度下限 %.2f" % extent[2], flush=True)

    w_in, h_in = cfg["size"]["c"]
    fig, ax = plt.subplots(figsize=(w_in, h_in), dpi=int(cfg["dpi"]["c"]))
    fig.subplots_adjust(left=0.062, right=0.955, top=0.955, bottom=0.080)
    K.setup_frame(ax, extent, cfg)

    im = ax.imshow(dem, extent=[npz_extent[0], npz_extent[1], npz_extent[2], npz_extent[3]],
                   cmap=cmap, norm=norm, origin="upper", interpolation="nearest", zorder=1)
    city_p = os.path.join(wd, "study_city.shp")
    if cfg["layout"].get("city_lines", True) and os.path.exists(city_p):
        city = K.read_shp(city_p)
        K.draw_city_lines(ax, city, color="white", lw=0.62, alpha=0.92, zorder=7.5)
        print("[市界] 叠加 %d 个地级单元界线" % len(city), flush=True)
    K.draw_province_lines(ax, prov, color="k", lw=cfg["style"]["prov_lw"], zorder=8)
    labels = K.resolve_labels(cfg, prov, extent)
    K.draw_labels(ax, labels, cfg)

    # ---------- 色带（先定位，比例尺再避开它） ----------
    import matplotlib.patheffects as pe
    _fg = [pe.withStroke(linewidth=2.2, foreground="white")]

    if use_h:
        # 底部空白带一行排开：左侧水平色带（下方刻度、上方 Low/High/DEM），右侧比例尺
        cw, ch, cy = 0.300, 0.024, 0.052
        cx0 = 0.070
        cax = ax.inset_axes([cx0, cy, cw, ch])
        cb = fig.colorbar(im, cax=cax, orientation="horizontal")
        cb.set_ticks(elev_ticks(vmin, vmax))
        cb.ax.tick_params(labelsize=7.0, length=2.0, width=0.5, pad=1.6)
        cb.outline.set_linewidth(0.5)
        for _lab in cb.ax.get_xticklabels():
            _lab.set_path_effects(_fg)
        _ty = cy + ch + 0.011
        ax.text(cx0, _ty, "Low : %d" % round(vmin), transform=ax.transAxes,
                fontsize=7.2, ha="left", va="bottom", path_effects=_fg, zorder=14)
        ax.text(cx0 + cw, _ty, "High : %d" % round(vmax), transform=ax.transAxes,
                fontsize=7.2, ha="right", va="bottom", path_effects=_fg, zorder=14)
        ax.text(cx0 + cw / 2.0, _ty, "DEM (m)", transform=ax.transAxes,
                fontsize=8.4, ha="center", va="bottom", path_effects=_fg, zorder=14)
        cbar_zone = [cx0 - 0.02, cy - 0.026, cw + 0.04, ch + 0.060]
        bar_default = (0.73, 0.058)
    else:
        if frac > 0.02:      # 压在陆地上：垫白底，保证刻度可读
            from matplotlib.patches import Rectangle
            ax.add_patch(Rectangle((pos[0] - 0.008, pos[1] - 0.030),
                                   pos[2] + 0.055, pos[3] + 0.108,
                                   transform=ax.transAxes, facecolor="white",
                                   edgecolor="none", zorder=13))
        cbar_zone = [pos[0] - 0.035, pos[1] - 0.075,
                     pos[2] + 0.150, pos[3] + 0.150]   # 含刻度数字与 DEM/High/Low 文字

    K.draw_scalebar(ax, extent, K.auto_scalebar_km(extent, cfg), fontsize=8.0,
                    mask=mask_land, mask_extent=npz_extent, avoid=[cbar_zone],
                    default=(bar_default if use_h else (0.5, 0.036)))

    if not use_h:
        cax = ax.inset_axes(pos)
        cb = fig.colorbar(im, cax=cax, orientation="vertical")
        cb.set_ticks(elev_ticks(vmin, vmax))
        cb.ax.tick_params(labelsize=7.2, length=2, width=0.5)
        cb.outline.set_linewidth(0.5)
        # 色带常挨着研究区边缘，刻度数字会被省界线穿过，加白色描边保证可读
        for _lab in cb.ax.get_yticklabels():
            _lab.set_path_effects(_fg)
        cx = pos[0] + pos[2] / 2.0
        # 用白色描边而不是白底方块：色带常落在研究区边缘，白底会遮掉一块地形和省界线
        ax.text(cx, pos[1] + pos[3] + 0.048, "DEM (m)", transform=ax.transAxes,
                fontsize=8.6, ha="center", va="bottom", path_effects=_fg, zorder=14)
        ax.text(cx, pos[1] + pos[3] + 0.016, "High : %d" % round(vmax), transform=ax.transAxes,
                fontsize=7.6, ha="center", va="bottom", path_effects=_fg, zorder=14)
        ax.text(cx, pos[1] - 0.018, "Low : %d" % round(vmin), transform=ax.transAxes,
                fontsize=7.6, ha="center", va="top", path_effects=_fg, zorder=14)

    title = cfg["titles"].get("c", "")
    if title:
        K.add_title(fig, title, y=0.978)

    out = os.path.join(wd, "Fig_c_Elevation.png")
    K.save_fig(fig, out, dpi=int(cfg["dpi"]["c"]), cfg=cfg)
    print("高程 %.0f ~ %.0f m" % (vmin, vmax), flush=True)
    print("saved %s  %.2f MB" % (out, os.path.getsize(out) / 1024 ** 2), flush=True)


if __name__ == "__main__":
    main()
