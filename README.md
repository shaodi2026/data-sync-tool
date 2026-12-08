# data-sync-tool — 数据同步工具

一个零依赖的 Python 数据同步工具：按主键比对 CSV/JSON 数据集，用内容哈希判定新增 / 更新 / 删除，冲突时按可配置策略裁决，每次同步都产出日志与对账报告，大批量同步支持断点续传。适合把一个系统的数据增量同步到另一个系统、报表数据管道落地、以及系统迁移后的数据对账。

## 核心功能

- 增量同步：主键比对判定新增 / 更新 / 删除，内容哈希（SHA-256）判定更新；字段顺序、数值类型差异（CSV 的字符串 vs JSON 的数字）经规范化后不误报更新。
- 冲突策略（可配置）：`source_wins`（源覆盖目标）、`target_wins`（保留目标）、`latest_wins`（按 `updated_at` 取较新者，平局或时间戳缺失时源优先）、`manual`（不覆盖，记录为待人工处理并附双方数据）。
- 同步日志与对账报告：每次同步记录源/目标条数、新增/更新/删除/冲突计数与主键明细；对账校验源与目标的条数、整集哈希及逐键差异（缺失、多余、不一致的主键清单）。日志可按 JSONL 追加落盘。
- 断点续传：分批同步时每批落盘中间快照与检查点文件（已完成批次、源数据哈希、冲突记录），中断后重跑同一命令即可从检查点续跑；源数据变化时自动从头重跑并明确标记。
- CSV / JSON 双格式：支持同格式同步与跨格式同步（如 JSON 源同步到 CSV 目标），目标文件不存在时自动创建。
- 命令行与 Python API 双入口，零第三方依赖，Python 3.11+。

## 使用场景

- 企业系统间数据同步：把业务系统导出的客户、订单、商品等数据增量同步到另一套系统，只处理变化的记录。
- 报表数据管道：定时把业务数据同步到报表落地文件，同步后用对账报告确认条数与内容一致，再供下游报表读取。
- 迁移对账：系统迁移或数据搬迁后，对新旧两份数据做逐键对账，快速定位缺失、多余与不一致的记录。
- 本地文件整理：两个目录/两份导出文件之间保持镜像，配合 `manual` 策略把冲突留给人工裁决。

## 安装

要求 Python 3.11+，无第三方依赖。

```bash
git clone <your-repo-url> data-sync-tool
cd data-sync-tool
pip install .
```

不安装也可以直接以源码方式运行：

```bash
PYTHONPATH=src python3 -m data_sync_tool.cli sync --source source.json --target target.json
```

## 快速开始

Python API：

```python
from data_sync_tool import SyncEngine, format_sync_report

source = [
    {"id": "1", "name": "Alice", "city": "Hangzhou", "updated_at": "2026-01-03T10:00:00"},
    {"id": "3", "name": "Carol", "city": "Beijing", "updated_at": "2026-01-02T10:00:00"},
]
target = [
    {"id": "1", "name": "Alice", "city": "Suzhou", "updated_at": "2026-01-01T10:00:00"},
]

result = SyncEngine(strategy="latest_wins").sync(source, target)
print(format_sync_report(result, sync_id="run-1"))
print(result.target_records)          # 同步后的目标数据
print(result.reconciliation.consistent)  # 对账是否一致
```

文件同步与断点续传：

```python
from data_sync_tool import sync_files, sync_files_batched

# 一次性文件同步（CSV/JSON 均可，目标不存在时自动创建）
sync_files("source.csv", "target.csv", strategy="source_wins")

# 分批同步：每批 500 条，中断后用相同参数重跑即可续传
outcome = sync_files_batched(
    "source.json", "target.json", "checkpoint.json",
    batch_size=500, strategy="latest_wins",
)
print(outcome.completed, outcome.batches_done, outcome.total_batches)
```

命令行：

```bash
data-sync-tool sync --source source.json --target target.json --strategy latest_wins --log sync.jsonl
data-sync-tool sync --source source.json --target target.json --checkpoint checkpoint.json --batch-size 500
```

## 真实示例输出

以下输出来自仓库自带 demo（`PYTHONPATH=src python3 examples/demo.py`）的实际运行结果，逐字摘录：

```text
=== incremental sync (latest_wins) ===
sync_id=demo-1 strategy=latest_wins
source_count=3 target_before=3 target_after=3
added=1 updated=1 deleted=1 unchanged=0 conflicts=2 source_won=1 target_won=1 manual_pending=0
added_pks=["3"]
updated_pks=["1"]
deleted_pks=["4"]
conflict pk=1 winner=source reason=latest_wins: source newer
conflict pk=2 winner=target reason=latest_wins: target newer
reconciliation:
  source_count=3 target_count=3 counts_match=true
  hashes_match=false
  missing_in_target=[]
  extra_in_target=[]
  mismatched=["2"]
  consistent=false
target_after:
{"city": "Hangzhou", "id": "1", "name": "Alice", "updated_at": "2026-01-03T10:00:00"}
{"city": "Nanjing", "id": "2", "name": "Bob", "updated_at": "2026-01-05T10:00:00"}
{"city": "Beijing", "id": "3", "name": "Carol", "updated_at": "2026-01-02T10:00:00"}

=== same data with source_wins ===
sync_id=demo-2 strategy=source_wins
source_count=3 target_before=3 target_after=3
added=1 updated=2 deleted=1 unchanged=0 conflicts=2 source_won=2 target_won=0 manual_pending=0
added_pks=["3"]
updated_pks=["1", "2"]
deleted_pks=["4"]
conflict pk=1 winner=source reason=strategy=source_wins
conflict pk=2 winner=source reason=strategy=source_wins
reconciliation:
  source_count=3 target_count=3 counts_match=true
  hashes_match=true
  missing_in_target=[]
  extra_in_target=[]
  mismatched=[]
  consistent=true

=== checkpoint resume ===
first_run completed=false batches_done=1/3 resumed=false
second_run completed=true batches_done=3/3 resumed=true
final_count=5 final_ids=['1', '2', '3', '4', '5']
reconciliation_consistent=true
```

第一段用 `latest_wins` 同步：id=1 源较新被更新，id=2 目标较新被保留，对账因此如实报出 `mismatched=["2"]`；第二段换 `source_wins` 后对账完全一致；第三段演示分批同步在第一批后停下、第二次运行从检查点续跑完成。

## 同步规则说明

- 主键字段默认 `id`，可用 `pk_field` / `--pk` 改为任意字段；主键缺失、为空或重复时直接报错，不做猜测合并。
- 更新判定：同主键记录先做规范化（数值、布尔、空值统一为字符串形式，字段顺序无关），再比对 SHA-256 内容哈希；哈希不同即视为冲突，进入策略裁决。
- 删除判定：目标中有、源中没有的记录默认删除；`delete_missing=False` / `--no-delete` 可保留这类记录，对账报告会把它们列在 `extra_in_target` 中。
- `latest_wins` 的时间戳字段默认 `updated_at`，支持 ISO-8601 字符串（可带 `Z`、可只有日期）与 epoch 数值；无时区的时间按 UTC 处理；时间戳缺失视为最旧，两边都缺失或平局时源胜出。
- 对账一致性 `consistent=true` 要求条数相等、整集哈希相等且无缺失/多余/不一致主键；`target_wins`、`latest_wins`、`manual` 策略下出现不一致是预期结果，报告会逐键列明。

## 限制

- 仅支持 CSV 与 JSON 两种文件格式，记录必须是扁平对象（嵌套结构会被当作整体字符串参与哈希，同步本身不做字段级合并）。
- 数据集需能整体载入内存；分批续传降低了中断重跑的成本，但源与目标仍以全量快照方式比对，不适合亿级流式同步。
- 主键按规范化字符串排序与比对（如 `"10"` 排在 `"2"` 之前），不做数值型主键的自然排序。
- 冲突裁决是整条记录级而非字段级：`latest_wins` 取整条较新的记录，不做逐字段合并。
- 检查点续传要求源文件在中断期间不变；源数据变化时工具会从头重跑（结果中 `restarted_due_to_source_change=true`），不做跨版本增量合并。
- 同步是单进程、单写者模型；不要让多个进程同时写同一目标文件或同一检查点。

## 变现对接：数据自动化服务

本工具是开源的同步引擎，可作为数据自动化服务的交付底座：

- 企业系统间数据同步：为客户搭建两套系统之间的定时增量同步（订单、客户、库存等），交付同步脚本、冲突策略配置与对账报告模板，客户按服务费付费，你负责配置与维护。
- 报表数据管道：把业务系统导出数据同步到报表落地层，附每次运行的对账校验结果，减少人工核对报表数据的工作量。
- 迁移对账服务：系统切换或数据搬迁后提供逐键对账报告（缺失、多余、不一致清单），作为迁移验收依据。

工具本身不承诺任何收入；服务定价、交付范围与客户数据合规由服务提供方与客户自行约定。客户数据只在本机/客户环境内处理，工具不联网、不上传任何数据。

## 路线图

- [ ] 字段级冲突合并（按字段时间戳逐字段取新值）
- [ ] 增量游标模式（只拉取 `updated_at` 之后变化的记录，免全量比对）
- [ ] 更多格式：JSON Lines、Excel 导出衔接、SQLite 表同步
- [ ] 同步前 dry-run 预览模式（只出报告不写目标）
- [ ] 对账报告导出 HTML/Markdown 便于交付客户

## FAQ

**这个工具能同步哪些格式的数据？**

支持 CSV 和 JSON 两种格式。JSON 需是对象数组（或带 `records` 数组的对象），CSV 需有表头行。源与目标可以是不同格式，例如把 JSON 源同步到 CSV 目标；数值在 CSV 里是字符串、在 JSON 里是数字时，工具会先规范化再比对，不会误报更新。

**冲突时以哪边为准？**

由策略决定：`source_wins` 以源为准，`target_wins` 以目标为准，`latest_wins` 以 `updated_at` 较新的一边为准（平局或时间戳缺失时源优先），`manual` 不覆盖任何一边、把冲突记录下来等人工处理。每次同步的报告会逐条列出冲突主键、胜出方与原因。

**同步中断了怎么办？**

用分批模式（`sync_files_batched` 或 CLI 的 `--checkpoint`）时，每批处理完都会把进度写入检查点文件。进程中断后，用完全相同的参数再跑一次即可从已完成的批次之后续跑，已处理的批次不会重复执行；若期间源数据变了，工具会检测到源哈希不一致并从头重跑，同时在结果里标记 `restarted_due_to_source_change`。

**怎么确认同步结果是对的？**

看同步报告末尾的对账段：`consistent=true` 表示源与目标条数相等、整集哈希相等且逐键内容一致；若为 `false`，报告会列出缺失、多余、不一致的主键清单（在 `target_wins`、`latest_wins`、`manual` 策略下这通常是策略预期的结果）。也可以用 `build_reconciliation` 对任意两份数据单独做对账。

## 开发与测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 examples/demo.py
```

测试包含随机对照用例：随机生成源/目标数据集，与独立的暴力参考实现（嵌套循环逐条比对）对照增量判定、四种冲突策略的最终结果与对账结论。

## 许可

MIT License，见 [LICENSE](LICENSE)。
