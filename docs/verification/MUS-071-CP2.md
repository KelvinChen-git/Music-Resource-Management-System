# MUS-071 CP2 · 首次输入、重复输入与有限等待

2026-12-27（America/Chicago）/ B，分支 `codex/MUS-071-encoding-cache`，base `cd3370d204f0e58af88471a41a1237c1f23f3129`。服务及建库 [e1298fa](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/e1298fa0bf032a7c6a84a9519d9b7ac4e394f6d1)。读 A 45b366229170f3af00456ba96fbada5946e5f61e、前 B c30001b6aed5fa9f9999f69681bcf4aeb3048113。见[实验 JSON](MUS-071-CP2.json)、[去标识逐次 CSV](MUS-071-CP2.csv)、[重叠实验](MUS-071-CP2-overlap.json)、[上轮](MUS-071.md)。

## 实验问题

1. 重复描述和新描述在同一条 Java 请求链上要等多久？使用 8 条已有短句和 192 条英文组合描述，后者为 12 种音色或编制 × 4 种伴奏或变化 × 4 类场景，按文本 SHA-256 排序。[固定输入](../../bench/discovery/load200.json) SHA-256 `76e4a0aafcfc23f10ff35355856a9912ae588ae236dab313eb8d60865e114f7e`。它们是人工构造的压测输入，没有质量标签或私有查询；音频、模型、登录、库、检索与返回均真实。
2. 一次只允许一个请求进入 worker 检索区时，短暂等待能否减少拒绝？新增内部启动参数 `--admission-wait-ms 0..500`，默认 0；开启后至多一个请求持有等待位，等待位占用时后续请求仍立即 busy，超时也返回原 503。此值只限制等许可的时间，不是请求总超时，也不限制 HTTP 线程总数。Java 8s RPC 超时、鉴权、候选与返回前复核、原有索引排序均不变。未启用多编码并发，不缓存权限或搜索结果。恢复默认时去掉此参数及 `--text-cache-size` 并重启 worker。

## 固定条件

- Debian 13 x86_64 / EPYC 9V74，9 个可见逻辑 CPU，约 9.7 GiB 可见内存，非独享。Corretto 17.0.21.1+2，MySQL Community 8.0.46，k6 0.57.0，Python 3.12.16，torch 2.6.0+cpu。独立 B 数据库 V001/V002，从既有授权原件重新上传、审核和绑定（ID 1、2），[来源](MUS-069.md)。2 首同作者开发录音、74 窗口，10s/5s，512 维。CLAP A identity 全文本 256 上限，FP32 CPU；OMP/MKL=2，OpenBLAS=1。构建 59.352s，索引标签按 B 验证工具固定为 mus071-real-01，仅用于此次新建的独立本地目录。特征和目录摘要与 CP1 相同，新 manifest 摘要 `6ff974f625dcc1cf75880b5c077648e9034a9d218d72912e79d8d1d23375c87b`，以完整摘要区分构建。未发布索引、媒体或权重。
- 同机 Java / MySQL / worker / k6，片段模式 K=10，1 RPS 恒定到达，8 VU，无重试。每档复用已加载模型，但重建独立 worker 与容量 128 的空缓存，计时前顺序预热相同 8 条。hot 轮只重复这 8 条；mixed 轮依次交替未见与预热，两个策略使用同一计划；first0–2 每档内查询从未进该实例缓存。窗口边界可能多发 1 条，保留真实计数；“首次”指该实例内首次，并非模型冷启动。k6 毫秒计时止于收到响应，成功需业务内容、区间、版本与指纹有效；分位数按成功请求 nearest-rank。按 UUID 核对 Java 与 worker 路径，拒绝的预热输入不算命中。单次短测、固定顺序，不能推断生产命中率、独立压力机容量、正式 SLA 或语义质量。


## mixed-02 · k6 分档实测

| 类型 | 等待上限 ms | 成功/实发 | busy | 成功 RPS | 成功 p50 / p95 / p99 ms | 热 / 首次 p95 ms | 编码 / 检索 p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| hot | 0 | 20/20 | 0 | 1.000 | 24 / 34 / 36 | 34 / — | 0.242 / 0.428 |
| mixed | 0 | 61/61 | 0 | 1.017 | 347 / 613 / 681 | 64 / 665 | 564.303 / 0.42 |
| mixed | 500 | 61/61 | 0 | 1.017 | 339 / 569 / 643 | 30 / 602 | 542.657 / 0.515 |
| first0 | 0 | 60/60 | 0 | 1.000 | 425 / 562 / 606 | — / 562 | 545.796 / 0.501 |
| first1 | 0 | 61/61 | 0 | 1.017 | 510 / 584 / 665 | — / 584 | 553.046 / 1.233 |
| first2 | 0 | 61/61 | 0 | 1.017 | 522 / 548 / 602 | — / 548 | 530.898 / 0.364 |

- 合计 324/324；发出 200 条不同描述，其中 200 条至少一次成功。busy 0，其他 503 共 0，429 共 0，超时 0，丢弃 0，缺 RPC 或 worker 记录 0。
- 两组 mixed 的 61 对 results 摘要均相同，均成功；成功请求准入 p95 分别 0.008 / 0.009 ms。该负载未产生可辨识的排队，不能将 613 与 569 ms 的差值归因于等待策略。
- 合并 first0–2 的逐次样本，成功 182/182，成功请求 p95 574 ms，编码中位数 469.241 ms、p95 545.796 ms。输入各异，不能当成相同负载的三次独立重复。

## 可控重叠：允许等待可以挽回请求，但有延迟代价

另开独立 Java / MySQL / worker，以 Python HTTP 客户端从回环 Java API 发起 24 对请求。按 0、500、500、0 ms 四个区块交替，每块新缓存预热第 0 条描述，随后 6 对。首个请求使用新描述，进入真实编码器时只设置信号，不额外阻塞或休眠；此时发起第二个请求查询已预热描述。两区块复用同一组首请求，以对照结果；下一组换 6 条。计时为请求发出到收到 HTTP 响应。单独比较，不计入恒定到达吞吐。

| 等待上限 | 首请求成功 | 首请求 p95 | 后到请求成功 | 确认 busy | 后到成功 p95 |
|---|---:|---:|---:|---:|---:|
| 0 ms | 12/12 | 531.669 ms | 0/12 | 12 | 无样本 |
| 500 ms | 12/12 | 568.401 ms | 11/12 | 1 | 545.506 ms |

首请求 12 对 results 均一致，11 个后到成功均命中且与各自预热结果完全相同。13 次拒绝均通过 worker 与 Java RPC 确认，缺记录 0。其中限时组的 1 次拒绝实际等候约 500.15 ms（调度和计时有开销）。样本很少，nearest-rank p95 即样本最大值。此测试有意制造重叠，不能估计真实生产忙碌比例。

## 失败与核验边界

- [首版驱动 2d36504](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/2d36504e4a376b43198f72d766b5a977e7a8955d) 的 mixed-01 完成六档，但跨策略比较报 Ranked results changed，进程退出 1。相同查询反复命中时摘要依然变化。在本地 HTTP 固定响应上，对 k6 的同一 res.json() 做 100 次序列化，原方法得到 15 个摘要，递归排序字段名后只有 1 个。这证实驱动会产生误报，无法反推旧轮每条响应相等。首轮整组剔除，不修补旧数据。
- [修正驱动 5dcfe74](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/5dcfe74dbf5faa044137f56e4e4acf0dd825cf42) 保留歌曲及片段数组顺序和实际解析的数值，只排除对象属性顺序影响。k6 回归覆盖键顺序、歌曲与片段顺序、1e-12 分数差。独立目录重跑；摘要只比较 results，不含请求 ID 和耗时。首次异常路径测试缺少 text_cache 字段触发 KeyError，改为明确拒绝不一致记录；复算模块从包导入时的路径错误也已修复。
- 机制检查为独立 Python 测试，使用合成或固定样本；脚本 test_discovery 17、test_discovery_cache 6、test_probe 4、test_mixed 3 项通过。另验证 CLI 拒绝 501ms，复算拒绝五类错误样本。模型初始化的 meshgrid、RoBERTa pooler 提示仍存在。无本轮浏览器、人评、训练或正式长测。

## 复现实验

从干净 B 槽按 [CP1 准备步骤](MUS-071.md) 准备本地工具、离线权重和音频，使用相同环境变量，在 e1298fa 完成 setup、Maven package、init-db、bind、build_discovery_index。此轮实际使用 `-DskipTests package`，没有把它算作 Java 单测。构建完成后在本次交付提交运行下列命令（P、D 继承 CP1；已有工作区只使用新运行名，不能重初始化现用库）。

```bash
umask 077
export D="$PWD/.local/b/mus071" P="$PWD/.local/b/mus068/venv/bin/python"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
"$P" scripts/test_discovery.py
"$P" scripts/test_discovery_cache.py
"$P" bench/discovery/test_probe.py
"$P" bench/discovery/test_mixed.py
"$D/k6" run --no-usage-report --address= --quiet bench/discovery/test_stable.js
"$P" scripts/restore_discovery_b.py run --run overlap-01 -- "$P" bench/discovery/contention.py
"$P" scripts/restore_discovery_b.py run --run mixed-02 -- "$P" bench/discovery/mixed_probe.py
"$P" bench/discovery/mixed_report.py --run "$D/mixed-02" --directory "$D/export-02"
# 仅依赖仓库数据和已有 Python 环境，复算本次交付
"$P" bench/discovery/mixed_report.py --directory docs/verification
```

导出时重查 k6 samples、summary、trace、分档结果、索引文件与 catalog 摘要。公开 CSV 只存测试条件、序号、请求输入下标、状态、耗时、路径及结果摘要，不含用户、JWT、请求 UUID、歌词或媒体。公开复算可检查 CSV 摘要、档次和输入覆盖、响应分组、计数、排名摘要及端到端分位数；没有原日志不能重新完成私有链路关联。重跑时的延迟、请求数及日志摘要可能不同。

## 决策和下一步

保留默认关闭。等待位能在刻意重叠时减少拒绝，但不会降低首次输入的编码成本。下一步在隔离实验中比较文本计算开销，先验证完整 token、向量差异、排序及片段边界，再评估是否调整实现。070 仍需更多有使用权的音频和独立压力机重复长测，随后继续导入恢复及索引回滚。
