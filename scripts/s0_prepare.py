# -*- coding: utf-8 -*-
"""s0_prepare.py —— 按研究区配置准备出图数据

产出（全部落在 paths.work_dir）：
  study_prov.shp    研究区省级面（字段 name / gb / en）
  study_city.shp    研究区地级单元（字段 name / gb / PROV / SEG / STATUS）
  dem.npz           res 分辨率的 DEM，研究区外为 nodata(-9999)
  clcd.npz          同网格 CLCD 6 类（原始 1~9 编码），研究区外为 0
  prep_meta.json    实际高程极值、地类统计、范围、格网尺寸

用法：
  <arcgispro-python> scripts/s0_prepare.py --config path/to/config.json [--force]

依赖 arcpy（栅格裁剪/重采样）；shapefile 与 PIL 由 ArcGIS Pro 环境自带。
"""
import argparse
import glob
import math
import json
import os
import shutil
import sys
import time

import numpy as np
import shapefile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figkit as K  # noqa: E402


def _find_shp(folder, candidates):
    """在目录（含一级子目录）里找第一个存在的候选文件名。"""
    for name in candidates:
        for root, _dirs, files in os.walk(folder):
            for f in files:
                if f.lower() == name.lower():
                    return os.path.join(root, f)
    raise SystemExit("在 %s 下找不到 %s" % (folder, " 或 ".join(candidates)))


def _write_shp(out, items, fields, prj_src):
    """items: [(record_dict, shape)]；fields: [(name, type, size)]"""
    w = shapefile.Writer(out, shapeType=shapefile.POLYGON, encoding="utf-8")
    for nm, tp, sz in fields:
        w.field(nm, tp, sz)
    for rec, sh in items:
        w.shape(sh)
        w.record(*[rec.get(nm, "") for nm, _tp, _sz in fields])
    w.close()
    for ext in (".prj", ".cpg"):
        src = os.path.splitext(prj_src)[0] + ext
        if os.path.exists(src):
            shutil.copyfile(src, os.path.splitext(out)[0] + ext)


def _north_up(arcpy, path, nodata, tag=""):
    """读取栅格为数组并自检行序：行 0 必须是北边。

    arcpy 不同版本对 RasterToNumPyArray 的行序约定不一致。这里沿西边界读一整列
    （明确以左下角为原点，所以该列第 0 个像元是最南），与数组第一列做正/反比对，
    哪种方向吻合就按哪种处理——比"单点探针"稳，省界处像元无值时也能判。
    """
    arr = arcpy.RasterToNumPyArray(path, nodata_to_value=nodata)
    arr = np.asarray(arr)
    arr = arr.astype("int16" if arr.dtype.kind in "iu" else "float32")
    try:
        r = arcpy.Raster(path)
        e = r.extent
        n = int(r.height)
        col = arcpy.RasterToNumPyArray(path, lower_left_corner=arcpy.Point(e.XMin, e.YMin),
                                       ncols=1, nrows=n, nodata_to_value=nodata)
        col = np.asarray(col).ravel()
        a = arr[:, 0]
        m = min(len(col), len(a))
        col, a = col[:m], a[:m]
        ok = (col != nodata) & (a != nodata)
        if ok.sum() >= 10:
            same = float(np.mean(col[ok] == a[ok]))          # 同为北起
            rev = float(np.mean(col[::-1][ok] == a[ok]))      # 数组为南起
            if rev > same + 0.15:
                arr = np.flipud(arr)
                print("  [行序] %s 数组为南起，已翻转（吻合 %.2f vs %.2f）"
                      % (tag, rev, same), flush=True)
            else:
                print("  [行序] %s 北起（吻合 %.2f vs %.2f）" % (tag, same, rev), flush=True)
    except Exception as ex:  # noqa: BLE001
        print("  [行序] %s 自检失败(%s)，按北起处理" % (tag, ex), flush=True)
    return arr


def _fill_holes(grid, holes, nodata):
    """把 holes 处的 nodata 用最近的有效像元填掉（省界被瓦片裁掉造成的边缘空洞）。"""
    if not holes.any():
        return grid
    from scipy import ndimage
    src = (grid == nodata)
    idx = ndimage.distance_transform_edt(src, return_distances=False, return_indices=True)
    filled = grid[tuple(idx)]
    grid[holes] = filled[holes]
    return grid


def _paste(dst, src, row0, col0):
    """把 src 贴到 dst 的 (row0, col0)，只填空缺。

    DEM 瓦片是按省界裁剪的**矩形**，省界外填 0；若把 0 当有效值，
    先贴上去的邻省矩形会占住整片区域，后贴的真数据反而进不来，
    图上就会出现大片 0 值平台（纯色方块）。所以 0 与异常负值一律视为空。
    """
    H, W = dst.shape
    h, w = src.shape
    sy = max(0, -row0); sx = max(0, -col0)
    dy = max(0, row0); dx = max(0, col0)
    ch = min(h - sy, H - dy)
    cw = min(w - sx, W - dx)
    if ch <= 0 or cw <= 0:
        return
    tgt = dst[dy:dy + ch, dx:dx + cw]
    add = src[sy:sy + ch, sx:sx + cw]
    m = (tgt == -9999) & (add > -1000) & (add != 0.0)
    tgt[m] = add[m]


def _match_province(bbox, allprov, min_ratio=0.5, min_iou=0.5):
    """找这片瓦片属于哪个省。判据分两段，顺序不能反。

    1) **bbox IoU ≥ min_iou 直接命中**。瓦片是按省界裁剪的矩形，正常情况下瓦片
       bbox 与所属省 bbox 几乎重合（辽宁 1.000、吉林 1.000）。这一档必须有：
       "交集占瓦片面积"的判据会被 bbox 极大的邻省蒙骗——内蒙古的 bbox 横跨
       97~126°E，与辽宁瓦片的交集同样是 100%，并列第一时先遍历到内蒙古就被留下，
       于是整片辽宁瓦片的真值被当成"省界外"抹成 nodata，图 c 上出现扇形的
       最近邻填充（曾把辽宁最高高程从 1336 m 压成 940 m）。
    2) IoU 都不高时（内蒙古被切成 4 块，单块 IoU 只有 0.19~0.34），回落原来的
       "交集占瓦片面积 ≥ min_ratio，都不达标再按 bbox 中心最近"。
    """
    x0, y0, x1, y1 = bbox
    area = max((x1 - x0) * (y1 - y0), 1e-9)
    best, bestr = None, 0.0
    iou_hit, best_iou = None, -1.0
    for _rec, sh in allprov:
        b = sh.bbox
        ix = max(0.0, min(b[2], x1) - max(b[0], x0))
        iy = max(0.0, min(b[3], y1) - max(b[1], y0))
        inter = ix * iy
        r = inter / area
        if r > bestr:
            best, bestr = sh, r
        pa = max((b[2] - b[0]) * (b[3] - b[1]), 1e-9)
        iou = inter / (area + pa - inter)
        if iou > best_iou:
            iou_hit, best_iou = sh, iou
    if iou_hit is not None and best_iou >= min_iou:
        return iou_hit
    if bestr >= min_ratio:
        return best
    # 兜底：瓦片可能是一块跨省 mosaic，交集比例不高，但中心一般仍落在本省内
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    best2, dmin = None, float("inf")
    for _rec, sh in allprov:
        b = sh.bbox
        d = math.hypot((b[0] + b[2]) / 2.0 - cx, (b[1] + b[3]) / 2.0 - cy)
        if d < dmin:
            dmin, best2 = d, sh
    return best2


def build_dem(cfg, arcpy, extent, tmpdir, allprov=None):
    lon0, lon1, lat0, lat1 = extent
    res = float(cfg["layout"]["res"])
    W = int(round((lon1 - lon0) / res))
    H = int(round((lat1 - lat0) / res))
    grid = np.full((H, W), -9999.0, dtype="float32")

    dem_dir = cfg["paths"]["dem_dir"]
    tiles = sorted(glob.glob(os.path.join(dem_dir, "DEM_*.tif")))
    if not tiles:
        raise SystemExit("dem_dir 下没有 DEM_*.tif：%s" % dem_dir)
    print("[DEM] 候选瓦片 %d 个，目标格网 %d x %d @ %g°" % (len(tiles), W, H, res), flush=True)

    used = 0
    t_all = time.time()
    for i, t in enumerate(tiles):
        r = arcpy.Raster(t)
        e = r.extent
        if (e.XMax <= lon0 or e.XMin >= lon1 or e.YMax <= lat0 or e.YMin >= lat1):
            continue
        out = os.path.join(tmpdir, "d%03d.tif" % i)
        t0 = time.time()
        arcpy.management.Resample(t, out, "%f %f" % (res, res), "BILINEAR")
        arr = _north_up(arcpy, out, -9999, os.path.basename(t))
        rr = arcpy.Raster(out)
        te = rr.extent
        # 瓦片是按省界裁剪的矩形，省界外填 0；BILINEAR 会在边界外带出 1~2 m 的
        # 伪值。按匹配到的省面再裁一次，避免邻省边界像元污染研究区最低值。
        if allprov:
            psh = _match_province((te.XMin, te.YMin, te.XMax, te.YMax), allprov)
            if psh is not None:
                msk = K.rasterize_mask([psh], (te.XMin, te.XMax, te.YMin, te.YMax),
                                       arr.shape)
                # 腐蚀 1 像元：行政区划面（简化的）与 DEM 裁剪面不完全重合，
                # 边界外一圈会留下 1~2 m 的插值伪值（曾把四川最低值拉成 1 m）
                if msk.sum() > 100:
                    from scipy.ndimage import binary_erosion
                    msk = binary_erosion(msk, iterations=2)
                arr[~msk] = -9999
        c0 = int(round((te.XMin - lon0) / res))
        r0 = int(round((lat1 - te.YMax) / res))
        _paste(grid, arr, r0, c0)
        used += 1
        print("  %-42s %.0fs" % (os.path.basename(t), time.time() - t0), flush=True)
        try:
            arcpy.management.Delete(out)
        except Exception:  # noqa: BLE001
            pass
    print("[DEM] 使用 %d 个瓦片，用时 %.1f min" % (used, (time.time() - t_all) / 60), flush=True)
    if used == 0:
        raise SystemExit("没有任何 DEM 瓦片落在研究区范围内，检查 dem_dir 与 extent")
    return grid


def build_clcd(cfg, arcpy, extent, tmpdir):
    lon0, lon1, lat0, lat1 = extent
    res = float(cfg["layout"]["res"])
    src = cfg["paths"]["clcd_tif"]
    if not src or not os.path.exists(src):
        raise SystemExit("paths.clcd_tif 不存在：%s" % src)
    box = "%f %f %f %f" % (lon0, lat0, lon1, lat1)
    clip = os.path.join(tmpdir, "c_clip.tif")
    rs = os.path.join(tmpdir, "c_rs.tif")
    print("[CLCD] 裁剪 %s" % box, flush=True)
    t0 = time.time()
    arcpy.management.Clip(src, box, clip, "#", "0", "NONE", "NO_MAINTAIN_EXTENT")
    arcpy.management.Resample(clip, rs, "%f %f" % (res, res), "NEAREST")
    arr = _north_up(arcpy, rs, 0, "CLCD")
    print("[CLCD] %.1f min，类别 %s" % ((time.time() - t0) / 60,
                                       np.unique(arr[arr > 0]).tolist()), flush=True)
    rr = arcpy.Raster(rs)
    c0 = int(round((rr.extent.XMin - lon0) / res))
    r0 = int(round((lat1 - rr.extent.YMax) / res))
    W = int(round((lon1 - lon0) / res))
    H = int(round((lat1 - lat0) / res))
    grid = np.zeros((H, W), dtype="uint8")
    # 用 _paste 的负偏移逻辑贴图（CLCD 背景为 0，不能用 -9999 判空）
    h, w = arr.shape
    sy = max(0, -r0); sx = max(0, -c0)
    dy = max(0, r0); dx = max(0, c0)
    ch = min(h - sy, H - dy); cw = min(w - sx, W - dx)
    if ch > 0 and cw > 0:
        grid[dy:dy + ch, dx:dx + cw] = arr[sy:sy + ch, sx:sx + cw]
    for f in (clip, rs):
        try:
            arcpy.management.Delete(f)
        except Exception:  # noqa: BLE001
            pass
    return grid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--force", action="store_true", help="忽略已有 npz，重新生成栅格")
    args = ap.parse_args()

    cfg = K.load_config(args.config)
    wd = K.work_dir(cfg)
    prov = K.resolve_provinces(cfg)
    admin = cfg["paths"]["admin_shp_dir"]
    prov_src = _find_shp(admin, ["china0650.shp", "中国_省.shp"])
    city_src = _find_shp(admin, ["中国_市.shp"])

    # ---------- 1. 省级面 ----------
    allprov = K.read_shp(prov_src)
    hit = {}
    for rec, sh in allprov:
        nm = str(rec.get("name", "")).strip()
        if nm in prov:
            hit[nm] = (rec, sh)
    missing = [p for p in prov if p not in hit]
    if missing:
        raise SystemExit("省界数据里找不到：%s（可用：%s）"
                         % ("、".join(missing), "、".join(sorted(r.get("name", "")
                                                               for r, _ in allprov))))
    items = []
    for nm, (rec, sh) in hit.items():
        items.append(({"name": nm, "gb": rec.get("gb", ""), "en": prov[nm]["en"]}, sh))
    prov_out = os.path.join(wd, "study_prov.shp")
    _write_shp(prov_out, items, [("name", "C", 40), ("gb", "C", 20), ("en", "C", 40)], prov_src)
    print("[省] %d 个：%s -> %s" % (len(items), "、".join(hit), os.path.basename(prov_out)), flush=True)

    # ---------- 2. 地级单元 ----------
    codes = {nm: prov[nm]["code"] for nm in prov}
    groups = cfg["study"].get("groups") or {}
    nodata = set(cfg["study"].get("nodata_units") or [])
    city_items = []
    n_nodata = 0
    for rec, sh in K.read_shp(city_src):
        gb = str(rec.get("gb", ""))
        code = gb[3:5] if len(gb) >= 5 else ""
        nm_prov = next((p for p, c in codes.items() if c == code), None)
        if nm_prov is None:
            continue
        nm = str(rec.get("name", ""))
        st = "NoData" if nm in nodata else "Sample"
        n_nodata += st == "NoData"
        city_items.append(({"name": nm, "gb": gb, "PROV": nm_prov,
                            "SEG": groups.get(nm_prov, ""), "STATUS": st}, sh))
    city_out = os.path.join(wd, "study_city.shp")
    _write_shp(city_out, city_items,
               [("name", "C", 40), ("gb", "C", 20), ("PROV", "C", 20),
                ("SEG", "C", 16), ("STATUS", "C", 10)], city_src)
    print("[市] %d 个单元（NoData %d）-> %s"
          % (len(city_items), n_nodata, os.path.basename(city_out)), flush=True)
    if not city_items:
        print("  !! 没有地级单元，图 b 将被跳过", flush=True)

    # ---------- 3. 范围 ----------
    extent = K.auto_extent(cfg, [sh for _r, sh in items])
    res = float(cfg["layout"]["res"])
    W = int(round((extent[1] - extent[0]) / res))
    H = int(round((extent[3] - extent[2]) / res))
    print("[范围] %.2f~%.2f°E, %.2f~%.2f°N  格网 %d x %d @ %g°"
          % (extent[0], extent[1], extent[2], extent[3], W, H, res), flush=True)

    mask = K.rasterize_mask([sh for _r, sh in items], extent, (H, W))
    print("[掩膜] 研究区占图幅 %.1f%%" % (100.0 * mask.mean()), flush=True)

    # ---------- 4. 栅格 ----------
    dem_npz = os.path.join(wd, "dem.npz")
    clcd_npz = os.path.join(wd, "clcd.npz")
    meta_p = os.path.join(wd, "prep_meta.json")
    meta = {"extent": list(extent), "res": res, "shape": [H, W],
            "provinces": {k: v["en"] for k, v in prov.items()}}

    need_dem = args.force or not os.path.exists(dem_npz)
    need_clcd = args.force or not os.path.exists(clcd_npz)
    if need_dem or need_clcd:
        arcpy = K.ensure_arcpy()
        if arcpy is None:
            raise SystemExit("数据准备需要 arcpy，请用 ArcGIS Pro 的 python.exe 运行")
        arcpy.env.overwriteOutput = True
        arcpy.env.pyramid = "NONE"
        tmpdir = os.path.join(wd, "_tmp_raster")
        os.makedirs(tmpdir, exist_ok=True)

    if need_dem:
        dem = build_dem(cfg, arcpy, extent, tmpdir, allprov)
        dem[~mask] = -9999.0
        holes = mask & (dem == -9999.0)
        if holes.any():
            print("[DEM] 研究区内 %.2f%% 像元无值（瓦片按省界裁剪所致），最近邻填充"
                  % (100.0 * holes.mean()), flush=True)
            dem = _fill_holes(dem, holes, -9999.0)
        # 海岸带伪负值：BILINEAR 把 0.01° 格元跨海岸线平均时，海底的负高程会被摊进
        # 岸线内侧的像元。辽宁 61 个像元 < -1 m、最低 -270 m，直接把色带下限拉到
        # -270，整片辽河平原的配色跟着被压平。判据用"占比"而不是"有无"：真实低于
        # 海平面的省份（新疆吐鲁番 -154 m）负值成片存在，占比远高于阈值，必须保留；
        # 岸线伪值只有零星几十个像元。超过阈值就原样保留，日志会说明。
        neg = mask & (dem < 0)
        if neg.any():
            frac = neg.sum() / max(int(mask.sum()), 1)
            if frac < 0.005:
                print("[DEM] 研究区内负值像元 %d 个（占 %.2f%% < 0.5%%），判为海岸线重采样"
                      "伪值，按 0 m 处理（%.0f m → 0）" % (neg.sum(), 100 * frac, dem[neg].min()),
                      flush=True)
                dem[neg] = 0.0
            else:
                print("[DEM] 研究区内负值像元 %d 个（占 %.2f%%），判为真实负高程，保留"
                      % (neg.sum(), 100 * frac), flush=True)
        np.savez_compressed(dem_npz, arr=dem, extent=np.array(extent))
        valid = dem[mask]
        meta["dem_min"] = float(valid.min())
        meta["dem_max"] = float(valid.max())
        print("[DEM] 保存 %s，有效值 %.0f ~ %.0f m"
              % (os.path.basename(dem_npz), meta["dem_min"], meta["dem_max"]), flush=True)
    else:
        print("[DEM] 已存在，跳过（--force 可强制重算）", flush=True)

    if need_clcd:
        clcd = build_clcd(cfg, arcpy, extent, tmpdir)
        clcd[~mask] = 0
        holes = mask & (clcd == 0)
        if holes.any():
            print("[CLCD] 研究区内 %.2f%% 像元无值，最近邻填充"
                  % (100.0 * holes.mean()), flush=True)
            clcd = _fill_holes(clcd, holes, 0).astype("uint8")
        np.savez_compressed(clcd_npz, arr=clcd, extent=np.array(extent))
        vals, cnts = np.unique(clcd[clcd > 0], return_counts=True)
        meta["clcd_counts"] = {int(v): int(c) for v, c in zip(vals, cnts)}
        print("[CLCD] 保存 %s，类别分布 %s"
              % (os.path.basename(clcd_npz), meta["clcd_counts"]), flush=True)
        try:
            shutil.rmtree(tmpdir)
        except Exception:  # noqa: BLE001
            pass
    else:
        print("[CLCD] 已存在，跳过", flush=True)

    # 统计量一律从 npz 现读，避免沿用上一次的旧值（旧值会让比例尺/色带错位）
    with np.load(dem_npz) as z:
        a = z["arr"]
        v = a[a != -9999]
        meta["dem_min"] = float(v.min())
        meta["dem_max"] = float(v.max())
    if os.path.exists(clcd_npz):
        with np.load(clcd_npz) as z:
            c = z["arr"]
        vals, cnts = np.unique(c[c > 0], return_counts=True)
        meta["clcd_counts"] = {int(k): int(n) for k, n in zip(vals, cnts)}
    print("[统计] 高程 %.0f~%.0f m，地类 %s"
          % (meta["dem_min"], meta["dem_max"], meta.get("clcd_counts", {})), flush=True)

    with open(meta_p, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print("[完成] %s" % meta_p, flush=True)


if __name__ == "__main__":
    main()
