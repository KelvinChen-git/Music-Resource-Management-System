# MUS-071 CP3 · 省去 CLAP 文本尾部填充的实测

B，2026-12-27 America/Chicago，[开发基线](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/405f9777e5ecc89067d315f3db3dd38b5de37b07)。实现与建库 `15815c63160cac979b37a6d485ab2def8347e63d`，配对程序 `009408bc65df690645460fa1f167ced4cf3f1ca2`，恒定到达程序 `b16202e6b465c3a87185bcdaefa9bb7eebed92ce`。见 [JSON](MUS-071-CP3.json)、[配对逐次数据](MUS-071-CP3.csv)、[k6 逐次数据](MUS-071-CP3-load.csv)。

## 改动与取舍

固定模型的 RoBERTa 只读取 input_ids 和 attention_mask。原流程把每个输入补到 256 位。现在仍先对未截断序列与完整 256 位批次做同样的 token、边界、右侧 padding 和 mask 校验；可选地只把通过验证的有效前缀（含起止符）送入模型，减少短输入的无效计算。超过 256 个 token 仍拒绝，绝不截断。保留原文本模型、离线缓存证据、音频预处理与索引格式。鉴权、候选过滤、返回前复核及媒体权限不变。

在 [069](MUS-069.md) 的真实 worker 命令上加 `--trim-text-padding` 试用，重启时去掉即回退，默认关闭；不改 Java 配置、索引或数据库。该选项不适用于合成索引。此处精度要求为 FP32 误差界而非逐位相等。近似并列的候选在更大库中仍可能换序，不据两曲结论默认上线。

## 无缓存配对 · padding-01

- 使用与 CP2 相同的[冻结 200 条工程描述](../../bench/discovery/load200.json)（有效 token 7–18，中位 15），不含用户日志、训练或人评。每组 50 条，固定与去填充先后顺序 AB / BA / AB / BA。每档新建回环 worker，复用同一模型权重，预热 1 条不同描述，不重试。应用缓存和等待均为 0。Python 从回环 Java API 串行请求 segment、K=10，从发出到读完 HTTP 响应，含连接；编码时间为 worker 自报阶段。两者均使用 nearest-rank，计时不含预热、模型加载和事后复算。
- 对 207 对请求逐次用前向钩子检查 RoBERTa 实际输入，非填充序列与未截断 token 逐位相同，掩码及输入长度符合对应策略。比较 Java 返回的有序 results（仅分数允许误差），复用本次请求捕获的向量在相同真实索引重算 whole_track；整曲复算不计作第二组 HTTP 请求。另通过真实接口烟测覆盖两种模式。
- 414 个成功请求均有 Java 搜索、RPC 和 worker 记录，均为缓存关闭且两首可见。所有配对的歌曲、片段 ID、排序、起止时间均一致。最大向量分量绝对差 3.8371e-7，最大 |1−cos| 3.8166e-12，片段和整曲路径含各片段的最大分数差均 8.3780e-7，低于预设 1e-5。没有以容差放宽顺序或时间。

| 200 条短描述，ms | p50 | p95 | p99 |
|---|---:|---:|---:|
| Java 固定长度 | 342.474 | 449.451 | 511.408 |
| Java 去填充 | 70.987 | 101.008 | 119.143 |
| 编码固定长度 | 326.505 | 436.917 | 500.482 |
| 编码去填充 | 57.935 | 85.843 | 101.203 |

200 对中去填充路径均更快，两个 p95 相比下降 77.53%，仅限本轮串行短输入。另 7 对不纳入该分位数：3、77、78、128、255、256 token 边界与 31 token 中文样例。256 位没有可移除填充，单次 290.402 → 344.927 ms，不能据此估计长文改善或退化。两端各一次 257 token 均返回 400 query_tokens_exceeded，未调用模型。

## 2 RPS 独立一轮 · load-01

配对通过后，另启应用和模型，不带输入钩子。k6 与应用同机，恒定到达 2 RPS、每档 60 秒、最多 8 VU、无重试。每种方式新建 worker，应用缓存和等待均关闭，各预热 4 条，再依次使用索引 8–128 的 121 条不同短描述（两档相同顺序，固定在先）。计时止于收到 Java 响应；成功需业务、ID、指纹、版本及区间合法；按 UUID 关联 Java 和 worker 记录。

| 模式 | 成功 / 实发 | 忙拒绝 | 成功 p50 / p95 / p99 ms | 编码 p95 ms | 检索 p95 ms |
|---|---:|---:|---:|---:|---:|
| 固定 256 | 107 / 121 | 14 | 410 / 571 / 592 | 512.148 | 0.502 |
| 去填充 | 121 / 121 | 0 | 77 / 115 / 126 | 95.805 | 0.359 |

固定组失败 p95 为 64 ms，14 项均为未获编码许可的 503；两组其他 503、429、超时、丢弃及缺失 RPC / worker 记录均为 0。分位数仅按成功样本计算，两组成功样本数不同。窗口边界额外发出一次，保留实发数，不能将其解释为扩容。真实使用效果仍需更大曲库、更长查询、独立压力机和重复长测；与 CP2 不同运行不作横向收益推算。

## 环境与复现

- 本次重建 B 私有目录，Debian 13 x86_64，AMD EPYC 9V74，9 个可见逻辑 CPU、9967 MiB 可见内存，非独享。Corretto 17.0.21.1+2、MySQL Community 8.0.46、k6 0.57.0，安装包摘要与 CP2 一致。Python 3.12.16、torch 2.6.0+cpu、transformers 4.51.3、laion-clap 1.1.7。CLAP A CPU FP32 identity fulltext256，模型、分词器、工具及日志摘要见 JSON。
- 复用 [069](MUS-069.md) 的两首已授权同作者开发录音；独立 MySQL V001/V002，重做上传、审核、绑定及建库。干净 15815c6，51.688 秒，74 个真实片段，10s 窗口、5s 步长，512 维。复用 B 验证槽约定标签 mus071-real-01，仅写新目录；manifest SHA-256 `3c545795fbcd32791b31dc8be84b8d748f236447df088af3278148455a45be4e`，特征与目录摘要和 CP2 相同。未提交权重、原始媒体、数据库或密钥。
- 按 [CP1](MUS-071.md) 的新槽步骤准备离线资产、工具和 WGETRC，从 15815c6 执行 setup、Maven -DskipTests package、init-db、bind 和 build_discovery_index；不要对现有数据库执行初始化。使用本次交付提交运行下列命令。重新实验要给 run 新名字并传入匹配的上一轮目录；使用独占端口 8081、8091、3308。

```bash
umask 077
export P="$PWD/.local/b/mus068/venv/bin/python"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
"$P" scripts/test_discovery_build.py
"$P" scripts/test_discovery.py
"$P" scripts/test_discovery_cache.py
"$P" bench/discovery/test_padding.py
"$P" bench/discovery/test_probe.py
"$P" bench/discovery/test_mixed.py
"$P" scripts/restore_discovery_b.py run --run padding-01 -- "$P" bench/discovery/padding_probe.py
"$P" scripts/restore_discovery_b.py run --run load-01 -- "$P" bench/discovery/padding_load.py .local/b/mus071/padding-01
# 仅读 Git 中的两份去标识 CSV、摘要与查询集，不需模型或数据库
python3 bench/discovery/verify_padding.py
```

本轮 Python 测试 25+17+6+2+4+3=57 项通过。真实接口检查 28 项通过，包括过滤、锁定、待审、删除、撤回、拒审、恢复、Range 与匿名访问。Java 构建成功但未跑 Java 单测，未重新跑浏览器。模型启动仍有 meshgrid 及 RoBERTa pooler 初始化提示。公开复算验证 CSV 摘要、实验分组、误差上界、分位数及成功和拒绝计数，不能代替重跑私有模型或日志核验。

## 下一步

保留显式启用方式。下一检查点测更长的多语言输入和近分候选的稳定性，补 070 授权扩库与独立长测，再评估默认开关。无正式 SLA、上线或语义质量结论。
