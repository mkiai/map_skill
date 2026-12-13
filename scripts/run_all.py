# -*- coding: utf-8 -*-
"""run_all.py —— 一键出图

  <arcgispro-python> scripts/run_all.py --config config.json
  可选：--only b,c   只出指定图（a/b/c/d）
        --skip-prep  跳过数据准备，直接用已有 npz

按顺序执行 s0_prepare -> s1_fig_a -> s2_fig_b -> s3_fig_c -> s4_fig_d，
任一环节失败立即中止，并打印实际输出文件。
三维图（原图 e）已从管线移除，脚本留档在 deprecated/ 下。
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STEPS = [
    ("0", "s0_prepare.py", "数据准备（省/市边界、DEM、CLCD）"),
    ("a", "s1_fig_a.py", "图 a 竖版中国定位图"),
    ("b", "s2_fig_b.py", "图 b 研究样本"),
    ("c", "s3_fig_c.py", "图 c 高程"),
    ("d", "s4_fig_d.py", "图 d CLCD"),
]
OUTPUTS = {
    "a": "Fig_a_Location.png",
    "b": "Fig_b_Research_sample.png",
    "c": "Fig_c_Elevation.png",
    "d": "Fig_d_CLCD.png",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--only", default="", help="只跑这些步骤，如 b,c 或 0")
    ap.add_argument("--skip-prep", action="store_true")
    ap.add_argument("--python", default=sys.executable)
    args = ap.parse_args()

    sys.path.insert(0, HERE)
    import figkit as K  # noqa: E402
    cfg_path = os.path.abspath(args.config)
    cfg = K.load_config(cfg_path)
    wd = K.work_dir(cfg)

    only = {s.strip() for s in args.only.split(",") if s.strip()}
    todo = []
    for key, script, desc in STEPS:
        if only:
            if key not in only:
                continue
        elif key != "0" and not cfg["figures"].get(key, True):
            continue
        if key == "0" and args.skip_prep:
            continue
        todo.append((key, script, desc))

    print("工作目录：%s" % wd, flush=True)
    print("研究区　：%s（%d 个省级单元）" % (cfg["study"]["name_cn"],
                                          len(cfg["study"]["provinces"])), flush=True)
    t0 = time.time()
    for key, script, desc in todo:
        print("\n=== %s ===" % desc, flush=True)
        t1 = time.time()
        r = subprocess.run([args.python, os.path.join(HERE, script),
                            "--config", cfg_path])
        if r.returncode != 0:
            print("\n[中止] %s 失败（exit %d），用时 %.1f min"
                  % (desc, r.returncode, (time.time() - t1) / 60), flush=True)
            sys.exit(r.returncode)
        print("--- %s 用时 %.1f min" % (desc, (time.time() - t1) / 60), flush=True)

    print("\n=== 产出 ===", flush=True)
    for key, _s, _d in STEPS:
        if key == "0":
            continue
        p = os.path.join(wd, OUTPUTS[key])
        if os.path.exists(p):
            print("  %-32s %.2f MB" % (OUTPUTS[key], os.path.getsize(p) / 1024 ** 2), flush=True)
        else:
            print("  %-32s 未生成" % OUTPUTS[key], flush=True)
    print("\n全部完成，总用时 %.1f min" % ((time.time() - t0) / 60), flush=True)


if __name__ == "__main__":
    main()
