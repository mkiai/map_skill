# -*- coding: utf-8 -*-
"""s5_fig_e.py —— 图 e：研究区三维地形（DEM 曲面 + 光照 + 省界 + 干流）

【已从管线移除，此处仅留档】2026-12 起不再出三维图。
若要恢复：把本文件拷回 scripts/，并在 figkit.DEFAULTS 里补回
    "figures" 加 "e": True、"dpi" 加 "e": 600、"titles" 加 "e": ""、
    "size" 加 "e": [9.0, None]、以及整段 "d3" 配置；
再在 run_all.STEPS 里加回 ("e", "s5_fig_e.py", "图 e 三维地形")。

画布高度、3D 轴位置由研究区投影后的长宽比自动推出（沿用 YREB 版实测系数），
垂直夸张、视角、相机距离均可在 config 的 d3 段覆盖。
"""
import argparse
import math
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, PowerNorm, LightSource  # noqa: E402
from scipy import ndimage  # noqa: E402
from scipy.ndimage import uniform_filter  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figkit as K  # noqa: E402

CMAP_ELEV = [
    (0.00, "#1d6b35"), (0.16, "#5ea54a"), (0.34, "#b9d46a"),
    (0.52, "#f2e08b"), (0.68, "#eda44a"), (0.84, "#d6612f"), (1.00, "#9c1b1b")]


def corridor_dist(pts, corridor):
    dmin = 1e9
    for i in range(len(corridor) - 1):
        a = np.asarray(corridor[i], float)
        b = np.asarray(corridor[i + 1], float)
        ab = b - a
        L2 = float(ab @ ab)
        if L2 == 0:
            dd = np.hypot(pts[:, 0] - a[0], pts[:, 1] - a[1])
        else:
            t = np.clip(((pts - a) @ ab) / L2, 0, 1)
            proj = a + t[:, None] * ab
            dd = np.hypot(pts[:, 0] - proj[:, 0], pts[:, 1] - proj[:, 1])
        dmin = min(dmin, float(dd.min()))
    return dmin


def seg_len_km(seg):
    if len(seg) < 2:
        return 0.0
    d = np.hypot(np.diff(seg[:, 0]) * 111.32 *
                 math.cos(math.radians(float(seg[:, 1].mean()))), np.diff(seg[:, 1]) * 110.95)
    return float(d.sum())


def load_rivers(cfg, extent):
    rv = cfg["rivers"]
    mode = rv.get("mode", "auto")
    if mode == "none":
        return [], "跳过"
    path = cfg["paths"].get("river_shp")
    if not path or not (os.path.exists(path) or os.path.exists(path + ".shp")):
        print("[河流] 未配置或找不到 river_shp，跳过", flush=True)
        return [], "无数据"
    lon0, lon1, lat0, lat1 = extent
    corridor = rv.get("corridor") or []
    min_km = float(rv.get("min_length_km", 15.0))
    out = []
    n_all = n_hit = 0
    for _rec, sh in K.read_shp(path):
        b = sh.bbox
        if b[2] < lon0 or b[0] > lon1 or b[3] < lat0 or b[1] > lat1:
            continue
        n_all += 1
        for seg in K.shp_rings(sh):
            seg = seg[(seg[:, 0] >= lon0 - 0.02) & (seg[:, 0] <= lon1 + 0.02) &
                      (seg[:, 1] >= lat0 - 0.02) & (seg[:, 1] <= lat1 + 0.02)]
            if len(seg) < 2:
                continue
            if mode == "corridor" and corridor:
                if corridor_dist(seg, corridor) > 0.10:
                    continue
            elif seg_len_km(seg) < min_km:
                continue
            out.append(seg)
            n_hit += 1
    if mode == "auto" and len(out) > 400:
        out = sorted(out, key=seg_len_km, reverse=True)[:400]
    print("[河流] 区内 %d 段，入选 %d 段（mode=%s）" % (n_all, len(out), mode), flush=True)
    return out, mode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = K.load_config(args.config)
    K.apply_font(cfg)
    wd = K.work_dir(cfg)
    d3 = cfg["d3"]

    dem_p = os.path.join(wd, "dem.npz")
    prov_p = os.path.join(wd, "study_prov.shp")
    for p in (dem_p, prov_p):
        if not os.path.exists(p):
            raise SystemExit("缺少 %s，请先跑 s0_prepare.py" % p)

    DEM, extent = K.load_npz(dem_p)
    DEM = np.ma.masked_equal(DEM, -9999)
    meta_p = os.path.join(wd, "prep_meta.json")
    meta = {}
    if os.path.exists(meta_p):
        import json
        with open(meta_p, encoding="utf-8") as f:
            meta = json.load(f)
    vmin = float(meta.get("dem_min", DEM.min()))
    vmax = float(meta.get("dem_max", DEM.max()))

    LON0, LON1, LAT0, LAT1 = extent
    NR, NC = DEM.shape
    step = int(d3["step"])
    sub = DEM[::step, ::step]
    lon1 = np.linspace(LON0, LON1, NC)[::step]
    lat1 = np.linspace(LAT1, LAT0, NR)[::step]
    Z = np.ma.filled(sub.astype(float), np.nan)

    LAT_C = (LAT0 + LAT1) / 2.0
    LON_C = (LON0 + LON1) / 2.0
    KX = 111.32 * np.cos(np.radians(LAT_C))
    KY = 110.95
    xkm = (lon1 - LON_C) * KX
    ykm = (lat1 - LAT_C) * KY
    Xg, Yg = np.meshgrid(xkm, ykm)

    # ---- nodata 填充 + 平滑（曲面连续、线条不抖） ----
    _mask = np.ma.getmaskarray(DEM)
    Zf = Z.copy()
    _nan = np.isnan(Zf)
    if _nan.any():
        _ind = ndimage.distance_transform_edt(_nan, return_distances=False,
                                              return_indices=True)
        Zf = np.where(_nan, Zf[tuple(_ind)], Zf)
    Zs_full = uniform_filter(Zf, size=3)

    # 曲面内缩 erode 个像元：最外一圈面片一半缺失，会拉出竖直"鱼鳍"
    core = ~_nan
    n_er = int(d3.get("erode", 1) or 0)
    if n_er > 0 and core.sum() > 100:
        from scipy.ndimage import binary_erosion
        core = binary_erosion(core, iterations=n_er)
    Zs = Zs_full.copy()
    Zs[~core] = np.nan
    # 线条也按同一圈内缩裁剪，避免线条浮在曲面边缘之外
    _CLIP = _mask
    _lt = int(d3.get("line_trim", 0) or 0)
    if _lt > 0:
        from scipy.ndimage import binary_erosion as _be
        _CLIP = _be(_mask, iterations=_lt)

    # ---- 视角与垂直夸张：近方形、落差大的研究区需要更高视角、较低夸张 ----
    xspan = float(xkm.max() - xkm.min())
    yspan = float(ykm.max() - ykm.min())
    ratio = yspan / max(xspan, 1e-6)
    VE = float(d3["ve"]) if d3.get("ve") else min(max(40.0 - (ratio - 0.65) * 40.0, 30.0), 40.0)
    elev = float(d3["elev"]) if d3.get("elev") else min(max(28.0 + (ratio - 0.65) * 50.0, 28.0), 38.0)
    ZG = Zs / 1000.0 * VE

    cmap = LinearSegmentedColormap.from_list("elev", CMAP_ELEV)
    norm = PowerNorm(gamma=0.45, vmin=vmin, vmax=vmax)
    DX_ = (xkm[1] - xkm[0]) * 1000.0
    DY_ = (ykm[1] - ykm[0]) * 1000.0
    ls = LightSource(azdeg=315, altdeg=42)
    RGB = ls.shade(Zf, cmap=cmap, norm=norm, vert_exag=float(d3["vert_exag"]),
                   dx=DX_, dy=DY_, blend_mode="soft")

    def z_smooth(pts):
        xi = np.interp(pts[:, 0], lon1, np.arange(len(lon1)))
        yi = np.interp(pts[:, 1], lat1[::-1], np.arange(len(lat1))[::-1])
        xi = np.clip(xi, 0, len(lon1) - 1.001)
        yi = np.clip(yi, 0, len(lat1) - 1.001)
        x0 = xi.astype(int); y0 = yi.astype(int)
        fx = xi - x0; fy = yi - y0
        G = Zs_full
        a = G[y0, x0]; b = G[y0, x0 + 1]; c = G[y0 + 1, x0]; e = G[y0 + 1, x0 + 1]
        return (a * (1 - fx) * (1 - fy) + b * fx * (1 - fy) +
                c * (1 - fx) * fy + e * fx * fy)

    def clip_runs(seg):
        lon_in = (seg[:, 0] >= LON0) & (seg[:, 0] <= LON1)
        lat_in = (seg[:, 1] >= LAT0) & (seg[:, 1] <= LAT1)
        xi = np.clip(((seg[:, 0] - LON0) / (LON1 - LON0) * (NC - 1)).round().astype(int),
                     0, NC - 1)
        yi = np.clip(((LAT1 - seg[:, 1]) / (LAT1 - LAT0) * (NR - 1)).round().astype(int),
                     0, NR - 1)
        ok = ~_CLIP[yi, xi] & lon_in & lat_in
        if ok.all():
            return [seg]
        runs, start = [], None
        for i, v in enumerate(ok):
            if v and start is None:
                start = i
            elif not v and start is not None:
                if i - start >= 2:
                    runs.append(seg[start:i])
                start = None
        if start is not None and len(seg) - start >= 2:
            runs.append(seg[start:])
        return runs

    def to_xy(lon, lat):
        return (np.asarray(lon) - LON_C) * KX, (np.asarray(lat) - LAT_C) * KY

    # ---- 画布：按投影后长宽比自动定高度（0.79 为 YREB 版实测系数） ----
    zvis = float(np.nanmax(ZG))
    yvis = yspan * math.cos(math.radians(elev)) + zvis * math.sin(math.radians(elev))
    w_in = float(cfg["size"]["e"][0])
    h_in = w_in * (yvis / max(xspan, 1e-6)) * 0.79
    h_in = min(max(h_in, 3.6), 7.2)
    if cfg["size"]["e"][1]:
        h_in = float(cfg["size"]["e"][1])

    fig = plt.figure(figsize=(w_in, h_in), dpi=int(cfg["dpi"]["e"]))
    ax = fig.add_subplot(111, projection="3d")
    side = 1.02 * w_in
    pos_h = side / h_in
    ax.set_position([0.012, 0.5 - pos_h / 2.0, 1.02, pos_h])
    ax.view_init(elev=elev, azim=float(d3["azim"]))
    try:
        ax.set_proj_type("persp", focal_length=0.9)
    except Exception:  # noqa: BLE001
        pass

    ax.plot_surface(Xg, Yg, ZG, facecolors=RGB, rstride=1, cstride=1,
                    linewidth=0, antialiased=False, shade=False, alpha=1.0)
    ax.set_box_aspect((xspan, yspan, zvis * float(d3["zscale"])), zoom=1.0)
    try:
        ax.dist = float(d3["dist"])
    except Exception:  # noqa: BLE001
        pass

    # ---- 省界 ----
    prov = K.read_shp(prov_p)
    for _rec, sh in prov:
        for seg in K.shp_rings(sh):
            for run in clip_runs(seg):
                run = run[::3] if len(run) > 40 else run
                zz = z_smooth(run) / 1000.0 * VE
                px, py = to_xy(run[:, 0], run[:, 1])
                ax.plot(px, py, zz + max(zvis * 0.004, 1.0), color="0.28",
                        lw=float(d3["prov_lw"]), zorder=10)

    # ---- 河流 ----
    rivers, _mode = load_rivers(cfg, extent)
    for seg in rivers:
        for run in clip_runs(seg):
            run = run[::2] if len(run) > 20 else run
            zz = z_smooth(run) / 1000.0 * VE
            px, py = to_xy(run[:, 0], run[:, 1])
            ax.plot(px, py, zz + max(zvis * 0.012, 3.0), color="#1668ad",
                    lw=float(d3["river_lw"]), zorder=11, solid_capstyle="round")

    ax.set_axis_off()
    title = cfg["titles"].get("e", "")
    if title:
        fig.text(0.046, 0.975, title, fontsize=12.5, va="bottom")

    out = os.path.join(wd, "Fig_e_3D_DEM.png")
    K.save_fig(fig, out, dpi=int(cfg["dpi"]["e"]), cfg=cfg)
    print("画布 %.2f x %.2f in，垂直夸张 %g，相机 %g" % (w_in, h_in, VE, float(d3["dist"])),
          flush=True)
    print("saved %s  %.2f MB" % (out, os.path.getsize(out) / 1024 ** 2), flush=True)


if __name__ == "__main__":
    main()
