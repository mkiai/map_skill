# map_skill — 研究区成套地图出图流水线

按「研究区」批量出论文级成套地图的 WorkBuddy 技能。给出一个或任意多个省级行政区，一次产出四张图，
共用一份 JSON 配置，范围、刻度、比例尺、标注位置、色带上下限全部自动推算，不需要改脚本代码。

| 图 | 内容 |
|---|---|
| **a. Location** | 竖版中国定位图。Albers 等积圆锥投影，含台湾、海南、南海诸岛与完整十段线（GS(2025)5996），叠加一级河流与首都五角星，研究区描橙边 |
| **b. Research sample** | 地级单元研究样本图。灰=样本、白底斜线=No data，省界可按上/中/下游分段着色 |
| **c. Elevation** | DEM 高程图。自定义绿→黄→红色带 + PowerNorm(0.45)，色带上下限取自数据实际极值 |
| **d. CLCD** | 土地利用 6 类（耕地/林地/草地/水域/裸地/不透水面） |

图 a 的合规硬约束：台湾、南海诸岛、十段线不得漏绘，用竖版全国图一次性画全，
不做「主图 + 南海小框」的双比例尺写法。

## 效果

辽宁（单省）：

- 范围 118.60–126.00°E、38.50–43.70°N，0.01° 格网 740×520，研究区占图幅 41.5%
- 高程 0–1295 m，14 个地级单元，地类 耕地 48.3% / 林地 35.0% / 草地 4.3% / 水域 1.6% / 不透水面 10.8%
- 除 `provinces` 与 `work_dir` 两处手填，其余版式参数均为自动推算

## 依赖

- **ArcGIS Pro 的 python 环境**（`arcpy` 用于栅格裁剪/重采样，shapefile 与 PIL 由该环境自带）
  ```
  D:/Program Files/ArcGIS/Pro/bin/Python/envs/arcgispro-py3/python.exe
  ```
- matplotlib / numpy / pyshp / scipy（同上环境已具备）
- 数据（路径在 `config.json` 的 `paths.*` 配，脚本不含硬编码路径）
  - GS(2024)0650 标准行政区划 shp：研究区筛选、地级单元
  - GS(2025)5996 标准地图：国界 / 海岸线 / 十段线 / 省级面（图 a 必填，缺文件直接报错）
  - 30 m DEM 瓦片（`DEM_*.tif`，逐省，省界外填 0）
  - 全国 CLCD 年度 tif（30 m，值域 1–9）
  - 一级河流线（可选，无河名属性，靠几何筛选）
  - 详见 `references/data-sources.md`

## 使用

```bash
PY="D:/Program Files/ArcGIS/Pro/bin/Python/envs/arcgispro-py3/python.exe"

# 一键出四图（首次数据准备 10–30 分钟）
"$PY" scripts/run_all.py --config ./config.json

# 只出部分图 / 复用已有 npz
"$PY" scripts/run_all.py --config ./config.json --only b,c,d
"$PY" scripts/run_all.py --config ./config.json --skip-prep
```

换研究区只改配置三处：`study.provinces`、`study.groups`、`paths.work_dir`。
`assets/` 下是五份现成样例：长江经济带 11 省（含上中下游分段）、四川、西藏、青海、新疆，
其中 `config_sichuan.json` 是「换成一个省」时的最小配置。

## 目录

```
SKILL.md              技能说明（配置字段表 + 验收清单 + 返工点）
scripts/figkit.py     共享库：Albers 投影、范围/刻度/比例尺自动推算、标注避让、版式配件
scripts/s0_prepare.py 数据准备：省/市界、DEM、CLCD → shp + npz + prep_meta.json
scripts/s1..s4        图 a / b / c / d
scripts/run_all.py    串行编排，任一环节失败立即中止
assets/               五份 config 样例 + 省份编码表（34 省简称/英文/两位码）
references/           数据源说明、规格、已知坑
deprecated/           三维地形图（原图 e）已从管线移除，脚本留档
```

## 已知坑（完整版见 `references/pitfalls.md`）

- DEM 瓦片按省界裁成**矩形**、省界外填 0，必须用省界掩膜，不能靠「等于 0 判空」
- 瓦片归属不能用「交集占瓦片面积」单判据：内蒙古 bbox 横跨 97–126°E，会把辽宁瓦片抢走，
  导致整片真值被当省界外抹掉 → 图 c 出现扇状最近邻填充。现行先按 bbox IoU 判，IoU 低才回落
- 海岸线上 BILINEAR 会把海底负高程平均进岸线像元（辽宁最低 −270 m），负值像元占比 < 0.5%
  时判为伪值钳到 0 m；真实低于海平面的省份（新疆吐鲁番 −154 m）占比高，会保留
- 十段线是 10 条独立笔画，**不能**按跳点切段，否则整条线被切成 3 km 小环、全部消失
- 海岸线 zorder 必须高于省界，否则沿海省外环把海岸线整条盖掉

## 环境

Windows + ArcGIS Pro 3.x，Python 3.x（arcgispro-py3）。输出 PNG 默认 300 dpi。
