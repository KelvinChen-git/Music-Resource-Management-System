# MUS-071 CP6 · 单等待位对混合查询的影响

B，2026-12-28 America/Chicago。基线 `5d68ceb44a25a505af2876bc5b1040d6b7216568`；准入诊断 `47110865ff49fbf92c50ff0379abb63eebeda8d4`，复验构建与驱动 [983670b](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/983670bf852489c2f86fcf7498e4bf6d3b98dd72)。见 [逐请求 CSV](MUS-071-CP6.csv)、[聚合与版本 JSON](MUS-071-CP6.json)、[独立复算](../../bench/discovery/verify_admission.py)。三个文件针对 admit-03；前一环境的 admit-02 只在本文另列汇总。

## 设计与改动

[CP5](MUS-071-CP5.md) 去填充加近分复核时，两次 503 都紧随超过 500 ms 发起间隔的查询。CP6 预先选定 150 ms 等待上限，检验有限等待能否减少忙拒绝。该值不是推导出的最佳配置。

- 一次只准一个请求进入检索区。不开启等待时，如许可已被占用则返回 503；开启时最多一名竞争者持有等待位，新请求不能越过它，满位或超时仍返回 503。启用等待时在同一把锁内先试取许可，失败才限时等待。内部日志增加 admission_outcome，区分 immediate、waited、busy、full、timeout。admission_ns 为准入总耗时；线程被抢占会使墙钟耗时超过设定值。公开响应和默认值不变。
- 同一个回环 Java 实例、MySQL 库、真实 CLAP A CPU FP32 模型。重新上传并审核 [069](MUS-069.md) 的两首同作者授权开发录音，绑定 B 测试库 ID，重建 mus071-real-01（10 秒窗、5 秒步长、74 窗、512 维，66.330 秒）。特征摘要与 CP5 相同。没有引入训练集、合成候选或人评。
- 先用固定 256 长度跑 90 条串行 Java 参考查询。负载阶段开启去填充与近分复核，关闭文本缓存。重新创建 worker，各预热 4 次；0、150、150、0 ms 四轮，k6 同机以 2 RPS 恒定到达，每轮 60 秒、最多 8 VU，不重试。CP5 同一份六语言输入（9–211 token），按相同顺序循环，包含边界迭代。segment，K=10，实际候选为 2。
- 每次成功均核对版本、指纹、时长、区间合法性，比较参考结果的歌曲和片段 ID、顺序、起止时间，歌曲和片段分数绝对差上限 1e-5。所有样本按 request_id 核对 Java RPC 与 worker，成功时另核对 Java 检索。只有未获许可且两端 503 才计为忙拒绝。分位数用 nearest-rank；合并两轮时从逐条样本重算。300 ms 内成功数以全部发出请求为分母，按 k6 毫秒计时（含等于 300）。

## 复验结果 · 2026-12-28

| 次序 | 等待上限 (ms) | 成功 / 发出 | 等待后成功 | 忙拒绝 | 成功 p95 / p99 (ms) | 等待者准入 p95 (ms) | 300 ms 内成功 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 114 / 121 | 0 | 7 | 562 / 672 | — | 60 |
| 2 | 150 | 120 / 121 | 3 | 1 | 498 / 632 | 85.072 | 70 |
| 3 | 150 | 121 / 121 | 3 | 0 | 474 / 633 | 129.09 | 74 |
| 4 | 0 | 116 / 120 | 0 | 4 | 488 / 582 | — | 63 |
| 合计 | 0 | 230 / 241 | 0 | 11 | 541 / 621 | — | 123 |
| 合计 | 150 | 241 / 242 | 6 | 1 | 485 / 633 | 129.09 | 144 |

### 资源和失败

| 上限 (ms) | 有效 RPS | 立即拒绝 / 满位 / 等待超时 | 拒绝 p95 (ms) | Python / Java / MySQL CPU 秒 | 总 CPU 秒 / 成功请求 |
|---|---:|---:|---:|---:|---:|
| 0 | 1.917 | 11 / 0 / 0 | 117 | 129.916 / 8.570 / 1.960 | 0.611 |
| 150 | 2.008 | 0 / 0 / 1 | 176 | 122.711 / 7.830 / 1.720 | 0.549 |

CPU 与 CP5 同口径：Python process_time 含同进程驱动，不含 k6 子进程；Java/MySQL 读 /proc/PID/stat 用户态加内核态，覆盖启动 k6 至收尾。单位成本包含失败和后台工作。有效 RPS 为成功数 / 120 秒。

## 判断

这一组不等待和等待 150 ms 的成功率分别为 95.4% 和 99.6%，300 ms 内成功比例分别为 51.0% 和 59.5%。业务 503 不是客户端超时；本轮客户端超时、429、丢弃迭代和未关联请求均为零。两档编码 p95 分别为 509.35 和 460.284 ms，包含复核成本。

按第 1/2、第 4/3 轮同序号配对，241 对中共同成功 230、均失败 1、仅等待组成功 10、仅立即组成功 0。未匹配的边界请求仅入分组总量。共同成功样本 p95 分别为 541、485 ms。四轮 471 个成功响应排序与区间全部一致，最大分数绝对差 6.062e-7。每档均触发 4 次固定重算；按输入顺序，紧随重算的请求在立即组 4 次均被拒，等待组 3 次等待后成功、1 次等待到期。
**保持默认 0 ms。** 两次独立运行中等待都减少了拒绝，但成功 p95 的变化方向相反（首次 526 → 580 ms，本轮 541 → 485 ms）；本轮成功 p99 仍从 621 升到 633 ms。叠加不同轮次的编码波动，无法将 p95 的差异全归因于等待。前一环境和本轮都未达到 300 ms 目标，不据此扩大等待上限或宣称稳定容量。2.008 RPS 含 k6 边界迭代，不能解读为超过设定到达率的持续能力。
## 等待期间撤回审核

此项独立于压测。测试驱动预占一个处理许可，监听实际限时获取的入口；另一个经过 Java 的读者请求已选出两首候选并进入等待后，管理员通过真实 API 拒审其中一首，确认等待锁仍在持有，然后释放许可。该项用 500 ms 上限为审核操作留出时间。没有模拟数据库、授权响应或编码器。

- 等待后获准，准入耗时 43.643 ms。worker 确认收到两首，Java 返回前重新查验，只交付另一首。原试听链接 404。
- finally 恢复管理员审核，重新查询结果与原先一致，旧地址 Range 请求恢复 206，复查 MySQL 状态。测试不涵盖已交付字节或浏览器端缓存。

## 复现与限制

无需私有资产：仓库根目录执行 `python3 bench/discovery/verify_admission.py`。校验 CP5 计划、输入与特征摘要，逐条核对分组、准入结果、分数差、超时、延迟与成功数，复算逐轮、汇总和匹配样本。公开表不含原始查询、身份、请求 ID 或响应，不能据此独立重做私有日志关联、权限变更和 CPU 采样。

真实运行：按 [CP5 的空槽步骤](MUS-071-CP5.md#复现) 准备已有使用权的本地资产、离线缓存、专用 3308/8081/8091、校验过的 JDK/MySQL/k6 工具和 CA。本轮在 B 独立目录重建。没有从外部获取音乐；不要对有数据的目录重复初始化。建库只在首次或新空槽执行；重新运行压测改用不存在的运行名。本轮在 `983670b` 建库并运行；完整交付提交也可用，新的构建证明和 manifest 哈希将不同。

```bash
umask 077
export D="$PWD/.local/b/mus071" P="$PWD/.local/b/mus068/venv/bin/python"
export ASSETS="$PWD/.local/b/mus068/assets"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
# 已按 CP5 完成 verify-only、setup 和工具安装
WGETRC="$D/wgetrc" python3 scripts/maven_local.py --slot b --java-home "$D/jdk" -- -B -ntp -DskipTests package
python3 scripts/restore_discovery_b.py init-db --run init-01
"$P" scripts/restore_discovery_b.py bind --run bind-01
"$P" scripts/build_discovery_index.py --slot b --catalog "$D/bound/catalog.json" --audio-root "$D/bound" --checkpoint "$ASSETS/model/music_audioset_epoch_15_esc_90.14.pt" --offline-cache "$ASSETS/hf-cache" --output "$D/index-01" --index-version mus071-real-01 --batch-size 2
"$P" scripts/test_discovery.py
"$P" bench/discovery/test_mixed.py
"$P" bench/discovery/test_probe.py
"$P" bench/discovery/test_padding.py
"$P" scripts/test_real_discovery_catalog.py
"$P" scripts/test_discovery_cache.py
"$P" scripts/test_discovery_build.py
WGETRC="$PWD/.local/b/mus071/wgetrc" python3 scripts/maven_local.py --slot b --java-home .local/b/mus071/jdk -- -B -ntp "-DargLine=-javaagent:$PWD/.local/b/maven/repository/net/bytebuddy/byte-buddy-agent/1.15.11/byte-buddy-agent-1.15.11.jar" -Dtest=DiscoveryHttpTest test
"$P" scripts/restore_discovery_b.py run --run admit-03 -- "$P" bench/discovery/admission_probe.py
```

### 环境和范围

- Linux 6.18.64 x86_64、AMD EPYC 9V74，9 个可见逻辑 CPU、9967 MiB 可见内存，非独享。Corretto 17.0.21.1+2、MySQL 8.0.46、k6 0.57.0；工具 SHA-256 逐个与 CP5 核对。Python、Torch、SDK、模型及构建摘要见 JSON。代理与凭据只留本地。模型初始组装仍有 meshgrid 和 RoBERTa pooler 消息，随后严格加载完整权重通过。
- Maven 打包成功；Python 检索、负载、绑定、缓存和构建 66 项通过，Java DiscoveryHttpTest 13 项通过（0 跳过），包括查询中撤权、锁定和媒体访问。未执行 Java 其余测试。公开 CSV 复算通过，另对临时副本篡改分数差、耗时、状态、序号、轮次、准入时间、准入原因、等待上限并同步更新摘要，8 个异常均被拒绝。
- 测试环境可用的授权开发录音仍是两首，绑定目录和上传目录中的同一文件不算新素材。未执行真实扩库、整曲并发、远程压力机、长测、训练、浏览器、人评或云部署。撤权测试人为占用许可，故障记录与 k6 数据分开。
- 运行结束后 3308、8081、8091 已关闭。现有导入台账支持重读回执，建库仍拒绝复用部分输出；下一步验证中断后安全恢复和索引版本回退，继续保留 070 真库扩容与独立压力机缺口。
## 上一环境 · 2026-12-27（仅保留原运行已核验的汇总）

上一环境在上传报告期间重启，远端保留 `983670b`，未收到本地报告提交 `01d819e`。下表直接来自当时通过校验的运行输出，不补造丢失的逐次记录或摘要。它与本次复验完全分开，不合并分位数或轮次。

- 代码：`47110865ff49fbf92c50ff0379abb63eebeda8d4` 增加准入诊断并重建索引，79.540 秒，manifest `ed0ef37182c9612c5d85b6af1154df1753250505dd0e980fe7cf41933a3579fd`。初版 `44b90e9` 的 admit-01 处理首轮时把 round-1 当作编码模式，CP5 复核断言终止驱动；原始日志可关联 110 成功、11 busy，未通过完整对照，排除。修正后使用 guarded 校验，核验后再标记轮次，保留原断言。admit-02 的驱动与本轮同一文件树。
- 当时的独立撤权实验等待 59.010 ms，2 个候选、返回 1 首，旧试听 404，恢复审核后 2 首、Range 206；不计入负载。Python 66 项、Java DiscoveryHttpTest 13 项通过。公开复算及 8 个修改样本拒绝检查当时通过，原始样本现已不可回读。

| 轮次 / ms | 成功 / 发送 | 等待成功 | 503 | 成功 p95 / p99 (ms) | 300 ms 内成功 |
|---|---:|---:|---:|---:|---:|
| 1 / 0 | 116/121 | 0 | 5 | 522 / 671 | 65 |
| 2 / 150 | 119/120 | 3 | 1 | 511 / 651 | 64 |
| 3 / 150 | 115/121 | 7 | 6 | 714 / 875 | 51 |
| 4 / 0 | 114/121 | 0 | 7 | 577 / 724 | 62 |

立即组 230/242，成功 p95 526 ms、p99 674 ms；150 ms 组 234/241，成功 p95 580 ms、p99 858 ms，7 次均为等待到期。300 ms 内成功比例 52.5% 和 47.7%。按相邻 A/B 和 B/A 轮次同序号比较，共同成功 225、均失败 3、仅等待成功 9、仅立即成功 4；共同成功样本 p95 也为 526 和 580 ms。464 个成功结果排序、区间一致，最大分数绝对差 6.062e-7。两档 Python / Java / MySQL CPU 秒合计分别为 132.681 / 8.770 / 2.310 和 140.317 / 10.490 / 2.260。
