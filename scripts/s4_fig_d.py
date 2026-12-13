# -*- coding: utf-8 -*-
"""s4_fig_d.py —— 图 d：CLCD 土地利用（6 类）

CLCD 原始 1~9 编码按研究惯例合并成 6 类：
  1 耕地 | 2+3 林地 | 4 草地 | 5+9 水域 | 6+7 裸地 | 8 不透水面（建设用地）
"""
import argparse
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import ListedColormap, BoundaryNorm  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figkit as K  # noqa: E402

CLASS_COLORS = ["#ffffff", "#f3e4a4", "#2f7d32", "#a8d36a",
                "#3b8fd4", "#e6ddc8", "#d9534f"]
CLASS_NAMES = ["Cropland", "Forest", "Grassland", "Water", "Bareland",
               "Construction land"]

# 底部插图块（比例尺、横排图例）共用的基线：两者底边齐平
BASE_Y = 0.018


def add_legend(ax, cfg, orient):
    """图例：横排（底部空白带内）或竖排（图内搜位）。

    底色必须写死 alpha=1.0：0.95 时下面的网格虚线、省界线、省名白描边会透出来，
    框内一层淡影，看着像被地图"污染"了。
    """
    hs = [Patch(facecolor=CLASS_COLORS[i + 1], edgecolor="0.35", linewidth=0.4,
                label=CLASS_NAMES[i]) for i in range(6)]
    hs.append(Patch(facecolor="white", edgecolor="k", linewidth=0.8,
                    label=cfg["study"]["name"]))
    if orient == "h":
        # matplotlib 图例是"按列填"的，7 项分 4 列 → 每列 2/2/2/1。
        # 直接按类别顺序给，读起来会跳（Cropland→Grassland→Bareland→Qinghai）。
        # 重排成奇偶位后，第一行正好是四类覆盖地类，第二行是其余三项。
        hs = [hs[i] for i in (0, 4, 1, 5, 2, 6, 3)]
        leg = ax.legend(handles=hs, loc="lower right", ncol=4, fontsize=8.2,
                        frameon=True, framealpha=1.0, edgecolor="0.55",
                        borderpad=0.5, labelspacing=0.42, handlelength=1.35,
                        handleheight=0.95, title="Legend", title_fontsize=8.6,
                        columnspacing=1.1, borderaxespad=0.0)
    else:
        leg = ax.legend(handles=hs, loc="lower right", ncol=2, fontsize=8.2,
                        frameon=True, framealpha=1.0, edgecolor="0.55",
                        borderpad=0.5, labelspacing=0.42, handlelength=1.35,
                        handleheight=0.95, title="Legend", title_fontsize=8.6,
                        columnspacing=0.9, borderaxespad=0.0)
    leg.set_zorder(13)
    leg.get_frame().set_linewidth(0.5)
    return leg



def recluster(raw):
    cls = np.zeros_like(raw)
    cls[raw == 1] = 1
    cls[(raw == 2) | (raw == 3)] = 2
    cls[raw == 4] = 3
    cls[(raw == 5) | (raw == 9)] = 4
    cls[(raw == 6) | (raw == 7)] = 5
    cls[raw == 8] = 6
    return np.ma.masked_equal(cls, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = K.load_config(args.config)
    K.apply_font(cfg)
    wd = K.work_dir(cfg)

    clcd_p = os.path.join(wd, "clcd.npz")
    prov_p = os.path.join(wd, "study_prov.shp")
    for p in (clcd_p, prov_p):
        if not os.path.exists(p):
            raise SystemExit("缺少 %s，请先跑 s0_prepare.py" % p)

    raw, npz_extent = K.load_npz(clcd_p)
    data = recluster(raw.astype("uint8"))
    prov = K.read_shp(prov_p)
    meta, extent = K.meta_and_extent(cfg, [sh for _r, sh in prov])

    w_in, h_in = cfg["size"]["d"]
    orient = str(cfg["layout"].get("legend_orient", "auto")).lower()
    if orient not in ("v", "h"):
        # auto：先试竖排（图内右下、底边压基线），不压研究区就用它；
        # 判不过才转横排，此时才需要为图例加高底部空白带
        lon0, lon1, lat0, lat1 = extent
        orient, _cov = K.auto_legend_orient(
            w_in, h_in, lambda ax: add_legend(ax, cfg, "v"),
            K.coarse_mask([sh for _r, sh in prov], extent), extent,
            (lon1 - lon0) / (lat1 - lat0), y0=BASE_Y,
            span=(0.080, 0.955), hspan=(0.062, 0.955), tag=" d")

    # 横排图例要占底部一整条空白带：先量出图例的实际高度（英寸），
    # 再据此把纬度下限往下推，让图例整块落在最南陆地以南。
    if orient == "h":
        probe, probe_ax = plt.subplots(figsize=(w_in, h_in), dpi=100)
        _leg_w, leg_h = K.legend_size_in(add_legend(probe_ax, cfg, "h"))
        plt.close(probe)
        extent = K.extend_south_for_band(extent, [sh for _r, sh in prov],
                                         leg_h, w_in, h_in, y0=BASE_Y)

    cmap = ListedColormap(CLASS_COLORS)
    norm = BoundaryNorm(np.arange(0, 8), 7)

    fig, ax = plt.subplots(figsize=(w_in, h_in), dpi=int(cfg["dpi"]["d"]))
    fig.subplots_adjust(left=0.062, right=0.955, top=0.955, bottom=0.080)
    K.setup_frame(ax, extent, cfg)

    ax.imshow(data, extent=[npz_extent[0], npz_extent[1], npz_extent[2], npz_extent[3]],
              cmap=cmap, norm=norm, origin="upper", interpolation="nearest", zorder=1)
    city_p = os.path.join(wd, "study_city.shp")
    if cfg["layout"].get("city_lines", True) and os.path.exists(city_p):
        city = K.read_shp(city_p)
        K.draw_city_lines(ax, city, color="white", lw=0.60, alpha=0.95, zorder=7.5,
                          casing=("#4a4a4a", 1.22))
        print("[市界] 叠加 %d 个地级单元界线" % len(city), flush=True)
    K.draw_province_lines(ax, prov, color="k", lw=cfg["style"]["prov_lw"], zorder=8)
    labels = K.resolve_labels(cfg, prov, extent)
    K.draw_labels(ax, labels, cfg)

    mask = K.coarse_mask([sh for _r, sh in prov], extent)
    leg = add_legend(ax, cfg, orient)
    # 两种形态共用一条基线：图例底边与比例尺条块底边齐平
    K.anchor_legend_baseline(ax, leg, y0=BASE_Y)
    if orient == "h":
        r = K.legend_rect(ax, leg)
        cov = K._coverage(mask, extent,
                          extent[0] + r[0] * (extent[1] - extent[0]),
                          extent[2] + r[1] * (extent[3] - extent[2]),
                          r[2] * (extent[1] - extent[0]),
                          r[3] * (extent[3] - extent[2]))
        print("[图例] 底部横排，占轴宽 %.2f、轴高 %.2f，压地 %.0f%%"
              % (r[2], r[3], 100 * cov), flush=True)

    # 比例尺固定在左半、与图例同一条基线；图例外框作为禁区，比例尺自然让到左侧
    K.draw_scalebar(ax, extent, K.auto_scalebar_km(extent, cfg), fontsize=8.0,
                    mask=mask, mask_extent=extent,
                    avoid=[K.legend_rect(ax, leg)],
                    y_fix=BASE_Y)

    title = cfg["titles"].get("d", "")
    if title:
        K.add_title(fig, title, y=0.978)

    out = os.path.join(wd, "Fig_d_CLCD.png")
    K.save_fig(fig, out, dpi=int(cfg["dpi"]["d"]), cfg=cfg)
    cnt = meta.get("clcd_counts") or {}
    if cnt:
        tot = sum(cnt.values())
        print("地类占比：" + "，".join("%s %.1f%%" % (k, 100.0 * v / tot)
                                       for k, v in cnt.items()), flush=True)
    print("saved %s  %.2f MB" % (out, os.path.getsize(out) / 1024 ** 2), flush=True)


if __name__ == "__main__":
    main()
