# -*- coding: utf-8 -*-
"""s2_fig_b.py —— 图 b：研究样本（地级单元）

灰色填充 = 研究样本；白底斜线 = No data；省界按 study.groups 分组着色，
未分组时统一黑线。比例尺、范围、刻度均自动。
"""
import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon as MplPoly, Patch, Rectangle  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figkit as K  # noqa: E402

# 底部插图块（比例尺、横排图例）共用的基线：两者底边齐平
BASE_Y = 0.018


def _legend(ax, hs, orient, ncol=1):
    """横排（底部空白带内，与比例尺同基线）或竖排（图内搜位）。

    底色 alpha 必须为 1.0：0.95 时下面的网格与省界会透进框里。
    """
    if orient == "h":
        return ax.legend(handles=hs, loc="lower right", ncol=max(1, ncol),
                         fontsize=7.6, frameon=True, framealpha=1.0,
                         edgecolor="0.55", borderpad=0.5, labelspacing=0.45,
                         handlelength=1.5, handleheight=1.05, columnspacing=1.4,
                         title="Legend", title_fontsize=7.8, borderaxespad=0.0)
    return ax.legend(handles=hs, loc="lower right", fontsize=7.0, frameon=True,
                     framealpha=1.0, edgecolor="0.55", borderpad=0.55,
                     labelspacing=0.5, handlelength=1.5, handleheight=1.05,
                     title="Legend", title_fontsize=7.4, borderaxespad=0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = K.load_config(args.config)
    K.apply_font(cfg)
    wd = K.work_dir(cfg)

    city_shp = os.path.join(wd, "study_city.shp")
    prov_shp = os.path.join(wd, "study_prov.shp")
    for p in (city_shp, prov_shp):
        if not os.path.exists(p):
            raise SystemExit("缺少 %s，请先跑 s0_prepare.py" % p)

    city = K.read_shp(city_shp)
    prov = K.read_shp(prov_shp)
    if not city:
        print("没有地级单元，跳过图 b", flush=True)
        return

    meta, extent = K.meta_and_extent(cfg, [sh for _r, sh in prov])
    study_name = cfg["study"]["name"]
    gcolors = cfg["study"]["group_colors"]
    groups = cfg["study"].get("groups") or {}

    # 省界分段与样本计数先算出来——图例要按它生成，好在建画布前量出图例高度
    present = []
    for rec, _sh in prov:
        seg_name = groups.get(str(rec.get("name", "")))
        if seg_name and seg_name not in present:
            present.append(seg_name)
    n_nodata = sum(1 for rec, _sh in city if str(rec.get("STATUS", "")) == "NoData")

    hs = [Patch(facecolor="#C9C9C9", edgecolor="#8f8f8f", label="Study sample")]
    if n_nodata:
        hs.append(Patch(facecolor="white", edgecolor="#4d4d4d", hatch="/////",
                        label="No data"))
    order = [g for g in gcolors if g in present] or present
    for g in order:
        hs.append(Line2D([0], [0], color=gcolors.get(g, "k"), lw=1.7,
                         label="%s of %s" % (g, study_name)))
    ncol = min(len(hs), 4)

    w_in, h_in = cfg["size"]["b"]
    orient = str(cfg["layout"].get("legend_orient", "auto")).lower()
    if orient not in ("v", "h"):
        # auto：先试竖排（图内右下、底边压基线），不压研究区就用它；
        # 判不过才转横排，此时才需要为图例加高底部空白带
        lon0, lon1, lat0, lat1 = extent
        orient, _cov = K.auto_legend_orient(
            w_in, h_in, lambda ax: _legend(ax, hs, "v"),
            K.coarse_mask([sh for _r, sh in prov], extent), extent,
            (lon1 - lon0) / (lat1 - lat0), y0=BASE_Y,
            span=(0.080, 0.988), hspan=(0.062, 0.955), tag=" b")

    # 横排图例要占底部一整条空白带：先量出图例实际高度（英寸），再据此下推纬度下限
    if orient == "h":
        probe, probe_ax = plt.subplots(figsize=(w_in, h_in), dpi=100)
        _leg_w, leg_h = K.legend_size_in(_legend(probe_ax, hs, "h", ncol))
        plt.close(probe)
        extent = K.extend_south_for_band(extent, [sh for _r, sh in prov],
                                         leg_h, w_in, h_in, y0=BASE_Y)
    lon0, lon1, lat0, lat1 = extent

    fig, ax = plt.subplots(figsize=(w_in, h_in), dpi=int(cfg["dpi"]["b"]))
    fig.subplots_adjust(left=0.062, right=0.955, top=0.988, bottom=0.080)
    ax.set_aspect("equal")

    # ---------- 地级单元 ----------
    for rec, sh in city:
        nod = str(rec.get("STATUS", "")) == "NoData"
        for seg in K.shp_rings(sh, min_pts=3):
            ax.add_patch(MplPoly(seg, closed=True,
                                 facecolor="white" if nod else "#C9C9C9",
                                 edgecolor="#4d4d4d" if nod else "#8f8f8f",
                                 linewidth=0.35, hatch="/////" if nod else None,
                                 zorder=3))

    # ---------- 省界 ----------
    for rec, sh in prov:
        nm = str(rec.get("name", ""))
        seg_name = groups.get(nm)
        color = gcolors.get(seg_name, "k") if seg_name else "k"
        for ring in K.shp_rings(sh):
            ax.plot(ring[:, 0], ring[:, 1], "-", color=color,
                    lw=1.7 if seg_name else 0.8,
                    solid_capstyle="round", solid_joinstyle="round", zorder=6)

    # ---------- 框、格网、指北针 ----------
    K.setup_frame(ax, extent, cfg)

    # ---------- 图例（没有 NoData 单元时不列这一项；hs 已在上面建好） ----------
    leg = _legend(ax, hs, orient, ncol)
    leg.set_zorder(12)
    leg.get_frame().set_linewidth(0.5)
    _mask = K.coarse_mask([sh for _r, sh in prov], extent)
    # 两种形态共用一条基线：图例底边与比例尺条块底边齐平
    K.anchor_legend_baseline(ax, leg, y0=BASE_Y)
    if orient == "h":
        r = K.legend_rect(ax, leg)
        cov = K._coverage(_mask, extent,
                          extent[0] + r[0] * (extent[1] - extent[0]),
                          extent[2] + r[1] * (extent[3] - extent[2]),
                          r[2] * (extent[1] - extent[0]),
                          r[3] * (extent[3] - extent[2]))
        print("[图例] 底部横排，占轴宽 %.2f、轴高 %.2f，压地 %.0f%%"
              % (r[2], r[3], 100 * cov), flush=True)

    K.draw_scalebar(ax, extent, K.auto_scalebar_km(extent, cfg), fontsize=8.0,
                    mask=_mask, mask_extent=extent,
                    avoid=[K.legend_rect(ax, leg)],
                    y_fix=BASE_Y)

    title = cfg["titles"].get("b", "")
    if title:
        K.add_title(fig, title, y=0.985)

    out = os.path.join(wd, "Fig_b_Research_sample.png")
    K.save_fig(fig, out, dpi=int(cfg["dpi"]["b"]), cfg=cfg)
    print("样本 %d 个，NoData %d 个" % (len(city) - n_nodata, n_nodata), flush=True)
    print("saved %s  %.2f MB" % (out, os.path.getsize(out) / 1024 ** 2), flush=True)


if __name__ == "__main__":
    main()
