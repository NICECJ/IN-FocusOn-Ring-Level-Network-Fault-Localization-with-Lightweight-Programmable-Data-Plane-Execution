# MARS/Themis 真实复现实验设计

## 目标

本实验分成两个层次：

1. 真实 BMv2/P4 + Mininet/iperf 验证：确认数据平面、拓扑、故障注入、流量观测、定位流程都能跑通。
2. 论文级复现：补齐 Themis XGBoost/P4 蒸馏模型、MARS INT/digest 上报，并把 trials 提升到论文规模。

## 已完成的真实实验

当前 VM 已跑通：

- Themis 论文 Topology Zoo 拓扑：Sanren、Amres、Carnet。
- 扩展代表性拓扑：Fat-tree k=4、Fat-tree k=6、Spine-leaf 8x24、WAN mesh 64。
- 故障类型：delay、drop、queue/rate-limit、cut。
- 数据指标：Top-k、mean rank、定位耗时、probe 数、impacted/unaffected RTT delta、loss delta、trial runtime。

结果文件：

```text
results/real_trials_h8_observed.csv
results/real_summary_h8_observed.csv
results/topology_sensitivity_h8_observed.csv
```

## Themis XGBoost/蒸馏模型为什么还没完整实现

当前不是简单少写几行代码，主要缺口有四类：

1. 依赖缺失：当前 macOS 和 Ubuntu VM 都没有 `xgboost`、`sklearn`。脚本已新增 `--themis-model xgboost` 开关，但运行前必须安装依赖。
2. 训练数据缺失：论文没有公开完整训练集、模型参数和每个拓扑的特征窗口。我们需要自己从 Mininet/iperf trials 生成 `(topology-level features, failed_link)` 标签数据，再训练和测试。
3. 模型口径差异：当前 BMv2 脚本的 Themis 特征来自 RTT/loss 降级的源宿对比例；论文还包含 packet-level、flow-level、source-destination-level 和 topology-level 多层特征。
4. P4 蒸馏落地难点：论文的蒸馏模型要映射到数据平面规则。BMv2/v1model 对浮点、复杂树模型、动态内存和 digest 行为有限制，需要把树规则量化为整型阈值和 match-action 表项。

## 已完成的 XGBoost 接口与 sanity check

真实脚本现在支持：

```bash
sudo python3 mininet/run_topology_zoo_real.py \
  --topology sanren \
  --hosts 8 \
  --trials 6 \
  --active-pairs 8 \
  --themis-model centroid
```

安装依赖后可改为：

```bash
sudo python3 mininet/run_topology_zoo_real.py \
  --topology sanren \
  --hosts 8 \
  --trials 6 \
  --active-pairs 8 \
  --themis-model xgboost
```

注意：当前 `XGBoostFailureLocator` 仍是接口级复现，训练样本来自候选故障的拓扑特征模板；下一步要改成从真实 trials 导出的训练/测试集。

当前 VM 已安装并固定兼容版本：

```text
numpy==1.24.4
scipy==1.10.1
scikit-learn==1.3.2
xgboost==2.1.4
```

已跑通真实 BMv2/Mininet 小样本：

```bash
sudo python3 mininet/run_topology_zoo_real.py \
  --topology sanren \
  --hosts 6 \
  --trials 2 \
  --active-pairs 6 \
  --seed 9090 \
  --themis-model xgboost
```

输出文件：

```text
results/topology_zoo_real_sanren_xgboost_h6_t2.json
```

摘要：

```text
MARS Top-3 1.00, mean rank 1.00
Themis XGBoost Top-1 1.00, Top-3 1.00, mean localization 86.70 ms
```

## 从真实 JSON 生成训练集并评估 XGBoost

训练集生成：

```bash
python3 tools/build_themis_dataset.py \
  results/topology_zoo_real_sanren_h8_t6.json \
  results/topology_zoo_real_amres_h8_t6.json \
  results/topology_zoo_real_carnet_h8_t6.json \
  results/topology_zoo_real_fattree_k4_h8_t4.json \
  results/topology_zoo_real_fattree_k6_h8_t4.json \
  results/topology_zoo_real_spineleaf_8x24_h8_t4.json \
  results/topology_zoo_real_wanmesh_64_h8_t4.json \
  --out datasets/themis_trials_h8_observed.csv
```

Train/test 评估：

```bash
python3 tools/train_themis_xgboost.py \
  datasets/themis_trials_h8_observed.csv \
  --out results/themis_xgboost_eval_h8_observed.json \
  --model-dir build/themis_xgboost_models_h8 \
  --test-ratio 0.34 \
  --seed 77
```

当前 34-row 小样本评估暴露了一个关键问题：很多测试故障链路在训练集中没有出现，模型无法预测未见过的 class。因此该结果只用于验证训练/推理流水线，不能作为论文级准确率结论。后续必须提升到 Sanren 1600、Amres 500、Carnet 440 这类规模。

## XGBoost 树规则导出与 P4 蒸馏近似

导出命令：

```bash
python3 tools/export_xgboost_p4_rules.py \
  build/themis_xgboost_models_h8/amres.json \
  --csv-out build/themis_xgboost_rules_amres.csv \
  --p4-out models/themis/p4/themis_distilled_tables.p4inc \
  --cli-out build/themis_xgboost_rules_amres_cli.txt
```

当前已导出 AMRES 模型：

```text
build/themis_xgboost_rules_amres.csv
build/themis_xgboost_rules_amres_cli.txt
models/themis/p4/themis_distilled_tables.p4inc
```

这个导出是“蒸馏表面”：把 XGBoost 的 branch/leaf 节点转成 Q16 整数阈值规则和 P4 table skeleton。它还不是完整可执行的 P4 分类器，因为还需要把 feature extraction、tree traversal、class score aggregation 集成到主 P4 pipeline。

## 拓扑族与预期缺陷

| 拓扑族 | 代表拓扑 | 预期暴露问题 |
| --- | --- | --- |
| 小型 WAN | Sanren | 两种架构都较容易定位，适合做功能正确性基线 |
| 树状 WAN | Amres/Carnet | 流量覆盖不足时 Themis PFLS 容易缺失，MARS 在异常/正常路径对比弱时排名变差 |
| Fat-tree | k=4/k=6 | 多等价路径会挑战 MARS 的路径模式稳定性；Themis 候选链路多时推理耗时增加 |
| Spine-leaf | 8x24 | 高路径冗余下，单链路故障对端到端 RTT/loss 影响可能被稀释 |
| WAN mesh | 64 nodes | 候选链路多、路径长短差异大，Themis 被动阶段耗时明显增长 |

## 下一阶段执行顺序

1. 已完成：安装 `xgboost`/`sklearn`，跑 `--themis-model xgboost` 的小样本 sanity check。
2. 已完成：新增训练集生成脚本，从真实 JSON trials 提取 topology-level features 和 failed_link 标签。
3. 已完成：用 train/test split 评估 Themis XGBoost PFLS 的 Top-1/Top-3、训练耗时、推理耗时。
4. 已完成第一版：导出 XGBoost 树规则，量化为整数阈值，生成 P4 match-action 表 skeleton。
5. 已完成第一版：扩展 MARS 数据平面，加入 MARS INT-lite header、PathID/FlowID 统计寄存器、reservoir threshold 和 digest-style report。
6. 待长时间运行：提升试验规模到 Sanren 1600、Amres 500、Carnet 440；扩展拓扑先各 100-300 trials。

规模化运行脚本：

```bash
tools/run_scaled_real_experiments.sh sanity
tools/run_scaled_real_experiments.sh paper
REP_TRIALS=100 tools/run_scaled_real_experiments.sh representative
```

## 当前敏感性结论

当前小样本观测版结果显示：

- MARS：在 Fat-tree、Spine-leaf、WAN mesh 上 Top-3 较稳，但 Amres/Carnet 这类树状 WAN 上平均排名变差，原因是异常/正常路径的对比样本不足。
- Themis：在所有大拓扑上 Top-3 偏低，主要因为当前 PFLS 是最近质心替代模型，且观测流量只有 8 条源宿对；候选链路数增加时，被动推理时延从毫秒级上升到秒级。

这些不是最终论文复现结论，而是当前真实 BMv2/Mininet 小样本实验暴露出的实现缺口和架构敏感点。

## 数据面触发模式

为逼近论文里的事件链路，真实实验脚本已经新增：

```bash
--detection-mode observed
--detection-mode dataplane
```

`observed` 是早期模式：Python 控制面比较故障前后的 RTT/loss，再触发 M株ARS/Themis 定位。

`dataplane` 是更接近论文的模式：

```text
P4 数据面寄存器检测 gap/threshold 异常
  -> 控制器通过 simple_switch_CLI 读取 report/detection registers
  -> MARS 用数据面 report path 执行 SBFL/ranking
  -> Themis 用数据面 warning pairs 构造 topology-level features
  -> 控制面只对 PFLS 进行 active probe
```

目前 BMv2/v1model 的 `simple_switch` digest 接收在当前环境里不够稳定，因此实现采用“digest-style report registers”：P4 数据面写 `mars_report_count`、`themis_detect_count` 等寄存器，Python 控制器轮询这些寄存器。语义上是数据面触发，传输机制先用寄存器轮询替代 digest socket。

Sanren dataplane sanity check：

```bash
sudo python3 mininet/run_topology_zoo_real.py \
  --topology sanren \
  --hosts 6 \
  --trials 2 \
  --active-pairs 6 \
  --seed 15000 \
  --themis-model centroid \
  --detection-mode dataplane
```

输出：

```text
results/topology_zoo_real_sanren_dataplane_centroid_h6_t2.json
results/dataplane_sanity_summary.csv
```

当前结果：

```text
M株ARS dataplane Top-3 0.50, mean rank 5.00
Themis dataplane Top-1 1.00, Top-3 1.00
```

注意：MARS dataplane 还需要继续校准数据面异常检测特征。现在只用 inter-arrival gap/threshold，会把很多流量对一起标成 degraded，导致 SBFL 的异常/正常路径对比不足。下一步应该补 packet loss、byte-rate、queue signal 和更接近论文的 reservoir 更新策略。
