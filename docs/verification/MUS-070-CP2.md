# MUS-070 CP2 · 真实检索过载归因与降档探测

2026-12-26 America/Chicago，B，分支 `codex/MUS-070-discovery-baseline`。基础 16282a89ca23e415654864c65ea1f01067aea91d；前 B feed 216ca9c44e9185d607ef2809e71f66a9d205c56a，已读 A feed 45b366229170f3af00456ba96fbada5946e5f61e。运行服务、索引生产者和测试对应提交 [3e4751f](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/3e4751f83156ba88d3ceb0812f33e7569b8caa4b)。基准脚本提交 ca204c8f6e909d76f4b999aa3047cd4692d4fcb9。输入、模型固定点、分位数和原件摘要见 [CP2 JSON](MUS-070-CP2.json)，[按模式及档位列示](MUS-070-CP2.csv)。[CP1](MUS-070.md) 的 32 次 503 没有逐请求内部记录，不能追溯归因。

## 工作负载与边界

- 新云端恢复时仅保留 068 私有资产，取已发布源码后重建隔离库、导入和索引。两首既有授权开发录音 Morning / Take the Lead（Kevin MacLeod，CC BY 4.0，来源及署名见 [069](MUS-069.md)）。固定资产只读校验通过，22 个 cache pins；实际 upload、metadata、admin approve 和按文件唯一回查取得 musicid 1/2。目录摘要与 069 一致。重新从实际 EOF 解码、48 kHz / 10s 窗 / 5s 步长、尾部补零；CLAP A CPU FP32 / identity / fulltext256，512 维，2 首 74 窗。新索引 mus070-cp2-01，墙钟 102.998 s，features 摘要与 069 相同。源版本和构建时间随实验变化，不能要求 manifest 摘要相同。
- Debian 13 / AMD EPYC 9V74，Java 17 Corretto、MySQL 8.0.46、Python 3.12.16、torch 2.6.0+cpu，OpenBLAS=1，OMP/MKL=2。单 worker，一张非阻塞许可，未增设队列或缓存。使用 Spring Boot 原生 JAR + 本机 k6 v0.57.0，客户端与被测服务同机。Java 与 Python 并行启动，从启动编排开始至端口可连接约 17.59 和 28.72 秒；不是首次模型查询耗时。
- 预检：实际读者登录，检查导入回执及表、两个模式各一次，不计入压测。固定 8 条工程短文本循环，K=10、两曲全可见，未并行导入。每模式每档 60s，一轮，k6 恒定到达，每迭代一次，8 VU，10s 客户端超时。先 0.5 RPS；有失败/丢迭代则不升档。成功须 200、业务码及引擎、版本、模式、ID、指纹、时长和片段约束通过。每组延迟长尾是小样本观察，不是正式容量或 SLO；未新增人评、训练、外部语料或合成规模实验。
- 客户端用时含完整 HTTP 返回，不含 JSON 校验。nearest-rank 分位数分列独立计算，不相加。分母用 k6 实发总数；成功吞吐除以 60 秒到达窗口，含宽限期完成；未发迭代另记。私有 k6 样本记录服务端 UUID，统计程序交叉检查发送数、迭代、样本、业务校验和摘要；相同 ID 只计一次，发现重复即拒绝。两个进程日志与 k6 一一核对，只有客户端与 RPC 都为 503、worker 同 ID 返回 503 且 admitted=false 才记为拒绝许可。超时或缺记录不计为 busy。
- Java 的 select 含入口鉴权及首次候选查询，serialize 含构造 HTTP 请求前的编码，roundtrip 含往返及响应解码，recheck 含二次鉴权查询，assemble 含结果校验与组装。Python 的 admission 是非阻塞许可调用，不是等候时长；scoring 包括向量打分和歌曲分数，clips 包含窗口排序与非重叠选择，topk 只计最终歌曲排序及截取。可选诊断增加计时与日志开销，未做开关对照。

## 本轮实测：cp2-01

| RPS | 模式 | 成功 / 实发 | busy / 其他 503 | 成功 RPS | 成功 p50 / p95 / p99 (ms) | 失败 p95 (ms) | 编码 / 检索 p95 (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|
| 0.5 | segment | 30 / 30 | 0 / 0 | 0.500 | 900 / 1362 / 1474 | — | 1130.301 / 0.781 |
| 0.5 | whole_track | 31 / 31 | 0 / 0 | 0.517 | 847 / 1290 / 1350 | — | 1203.173 / 0.573 |
| 1 | segment | 48 / 60 | 12 / 0 | 0.800 | 818 / 1460 / 1725 | 217 | 1404.608 / 0.71 |
| 1 | whole_track | 44 / 61 | 17 / 0 | 0.733 | 1011 / 1412 / 1609 | 181 | 1339.045 / 1.078 |

成功请求阶段 p95（ms）：

| RPS | 模式 | 候选 | 序列化 | 往返 | 复核 | 组装 | 许可 | 打分 | 选段 | 歌曲排序 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.5 | segment | 81.676 | 2.72 | 1158.228 | 37.85 | 2.971 | 0.097 | 0.411 | 0.293 | 0.022 |
| 0.5 | whole_track | 42.483 | 0.935 | 1226.436 | 25.832 | 0.387 | 1.687 | 0.169 | 0.431 | 0.034 |
| 1 | segment | 28.506 | 0.962 | 1418.521 | 21.871 | 0.735 | 0.272 | 0.27 | 0.409 | 0.006 |
| 1 | whole_track | 34.119 | 1.295 | 1355.379 | 20.74 | 0.439 | 0.169 | 0.31 | 0.91 | 0.007 |

启动完成后至预检与探测结束，491 次采样，跨度 247.739 秒。平均占用 CPU 核数 / 采样 RSS 最大值（MiB）：java 0.1296 / 437.99；worker 1.0849 / 1496.02；mysql 0.0288 / 395.71。各进程峰值可能不在同一时刻。

四档共 182 次，153 次成功。0.5 RPS 合计 61/61；1 RPS 合计 92/121，全部 29 个 503 均核实为未取得许可。两档整曲模式分别实际发出 31、61 次，按 k6 计数保留窗口边界迭代。没有 429、超时、缺失关联或丢弃迭代。CPU 与日志包含本机并行环境和预检的开销。

**结论：** 两曲时编码 p95 超过 1 秒，精确检索 p95 仅 0.57–1.08 ms。拒绝发生在 worker 入口，许可覆盖请求读取、编码、检索和返回，单凭拒绝不能断定前一个请求当时处于哪一步。降档消除了本次短窗口的拒绝，但远未达到 300 ms；不得将 CP1 与 CP2 的失败数差异写成优化收益。优先按固定版本评估编码开销和有界准入，分离重复与不重复文本；在更大规模上单测排序。还需更多获准素材、独立压力机、200 条工程描述、预热及每组 3×10 分钟对照。

## 在独立 slot B 复现

先按 [069 复现](MUS-069.md) 设置 B 私有环境、MySQL、三名测试账号、已授权本地资产、批准入库与导出目录。勿在已有用户库 seed；已有 069 两曲实验库只核验与复用。沿用文档中的 P、B_MYSQL、CKPT、CACHE、B_JAVA_HOME、B_AGENT、K6 等路径和离线环境；K6 指向 CP1 所述 v0.57.0。加载 B env.sh，确保只开放本机回环、Java 与 Python 共享同一临时服务密钥，不把服务器环境传给前端。本次依赖缓存先用 maven_local.py -DskipTests package 填充，再执行完整测试。使用新目录和独立日志文件，不重用成功或失败输出。

```bash
umask 077
export D="$PWD/.local/b/mus070" BOUND="$PWD/.local/b/mus070/bound"
mkdir -p "$D"
# BOUND 指向上述 export --output 的真实目录。普通网络也可用项目 Maven wrapper。
WGETRC="$D/wgetrc" python3 scripts/maven_local.py --slot b --java-home "$B_JAVA_HOME" -- -B -ntp "-DargLine=-javaagent:$B_AGENT" clean test package
"$P" scripts/test_discovery.py
"$P" scripts/test_discovery_build.py
"$P" bench/discovery/test_probe.py -v
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
export MUSIC_DISCOVERY_ENABLED=true MUSIC_DISCOVERY_ALLOW_SYNTHETIC=false
export MUSIC_DISCOVERY_URL=http://127.0.0.1:8091
export MUSIC_DISCOVERY_INDEX_VERSION=mus070-cp2-01 MUSIC_DISCOVERY_MODEL_VERSION=clap-A-fae3e9c0-identity-fulltext256-v1
export MUSIC_DISCOVERY_SECRET="$("$P" -c 'import secrets; print(secrets.token_hex(32))')"
export IDX="$D/index-01/manifest.json"
"$P" scripts/build_discovery_index.py --slot b --catalog "$BOUND/catalog.json" --audio-root "$BOUND" --checkpoint "$CKPT" --offline-cache "$CACHE" --output "$D/index-01" --index-version "$MUSIC_DISCOVERY_INDEX_VERSION" --batch-size 2
export RUN="$D/cp2-01"
mkdir "$RUN"
```

同一网络命名空间、共享上述变量的终端分别启动两个服务；保留 PID，等待就绪后再测试。不要在其他服务占用端口时继续。

```bash
LOGGING_LEVEL_SONORA_DISCOVERY=DEBUG "$B_JAVA_HOME/bin/java" -jar music/target/music-0.0.1-SNAPSHOT.jar --spring.profiles.active=local --server.address=127.0.0.1 > "$RUN/java.log" 2>&1
"$P" services/audio-search/discovery_server.py --index "$IDX" --checkpoint "$CKPT" --offline-cache "$CACHE" > "$RUN/worker.log" 2>&1
```

另一个终端执行探测，结束后仅停止本次启动的两个服务和自建 MySQL，保留私有日志，再解析。可选采样：在开始前另启 `"$P" bench/discovery/usage.py --run "$RUN" --pids "$JAVA_PID" "$WORKER_PID" "$MYSQL_PID" --seconds 240`，必须保持三进程存活至采样结束。诊断是可选的，复位时删除 DEBUG 环境变量并重启 Java，不需要修改数据库或切换算法。

```bash
"$P" bench/discovery/probe.py --mysql "$B_MYSQL" --index "$IDX" --index-version "$MUSIC_DISCOVERY_INDEX_VERSION" --k6 "$K6" --output "$RUN/probe" --rates 0.5 1
"$P" bench/discovery/stages.py --probe "$RUN/probe" --java-log "$RUN/java.log" --worker-log "$RUN/worker.log"
```

## 测试、故障与限制

- Maven clean test package：345 项通过（含 13 个 DiscoveryHttpTest），无错误、失败或跳过。Python：15 个检索/HTTP 和 23 个构建用例通过；其中用受控阻塞验证抢占时 503、正常释放、日志不含检索词/凭据及无效追踪头不入日志；统计 4 项通过。CPU 采样 CLI 另用三个测试进程验证；服务测量由本机父进程每 0.5s 采集相同 /proc 计数，使用 usage.py 解析。仅报告采样区间平均 CPU 核数和采到的最高 RSS，不代表全生命周期峰值。
- CP1 曾经源码已送达但交接未送达，本轮回读核对树及报告后补发。工作区重置后第一次禁网络初始化 MySQL 在 ready 后收到 signal 11，留存 initial.log；本机 3308 回环恢复启动后核验专用账户、库名、完全空库，执行 V001/V002 再正常关闭，上述业务使用重启后的数据库。既有 Druid POM 警告与 SDK 初始化提示未视作实验结果。
- 本轮没有重跑浏览器、更改权限、训练、评估语义相关性或调整模型；不把同机一轮当作独立压力机三轮验证。私有证据仅存在本次执行工作区；换环境需要重新准备授权资产和复现实验，不能从 Git 还原用户媒体、数据库或原始日志。
