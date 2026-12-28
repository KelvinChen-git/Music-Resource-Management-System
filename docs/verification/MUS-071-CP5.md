# MUS-071 CP5 · 多语言长短混合查询的 Java 接口实测

B，2026-12-27 America/Chicago。基线 `6594b367552546de256483ba514652a2867444c0`，压测和建库代码 [7244cf6](https://github.com/KelvinChen-git/Music-Resource-Management-System/commit/7244cf673e778b487d46081ab92f4f1b3741a20a)。见 [逐请求 CSV](MUS-071-CP5.csv)、[聚合与版本 JSON](MUS-071-CP5.json)、[公开复算](../../bench/discovery/verify_guarded.py)。

## 对照设计

- 在独立 B 槽创建 MySQL V001/V002 测试库，重新上传 [069](MUS-069.md) 的两首同作者授权开发录音，管理员审核，绑定数据库 ID 1、2。以干净提交重建 mus071-real-01：10 秒窗口、5 秒步长、74 个片段、512 维，耗时 68.411 秒。manifest SHA-256 `ab8ac0f95ab7ced79608f9ee9a09080f18fd1b553fa22919f78cb89aa610b949`，特征 SHA-256 `b435475058b8dc1c2090ff3c4e443c65362565dedb8e1e7695033d2a3fbda666` 与 CP4 相同。无模型训练、合成人工扩库或人评。
- [CP4](MUS-071-CP4.md) 90 条有效输入，六种语言、每种 5 个短句起点 × 3 档长度，按模型实际分词确认，计划摘要不变。每轮按语言穿插三档，每轮换一个起点后旋转长度顺序。部分长句为工程拼接，不代表用户流量分布。
- 同一 CPU FP32 权重、同一 Java 实例、相同可见集合。每档新建实际 HTTP worker，清空状态，禁用缓存和排队；各预热 4 次，不计入样本。固定路径补至 256 token；保护路径去尾部填充，候选近分时沿用 CP4 固定重算。两档均经 Java 鉴权与返回前复核。segment、K=10、每请求两首可见，浏览器 API 不变。
- 串行阶段固定在先，保护在后，逐对比较完整有序 results。并发阶段反序，k6 同机恒定到达 2 RPS，每档 60 秒，最多 8 VU；完成 90 个输入后从头循环。按实际迭代计数，包含边界请求，失败不重试。每个成功响应核对版本、内容指纹、时长与片段合法性；再与同一输入的固定串行结果核对排名、片段 ID、起止、分数（绝对误差 ≤ 1e-5）。通过 request_id 关联 Java search、RPC 和 worker；只有 RPC 和 worker 同为 503 且未获许可才归为 busy。
- 延迟从客户端发起到读完响应，含 HTTP，串行用 perf_counter_ns、k6 用 Date.now，分位数取 nearest-rank；成功和失败分开计算。有效 RPS = 成功数 / 60 秒。**拒绝会改变成功样本的长度分布**，并发组的成功 p95 不可单独视作加速比。

## 成功请求与拒绝

| 阶段 | 路径 | 成功 / 发出 | busy 503 | 复核 | 成功 p50 / p95 / p99 (ms) | 错误 p95 (ms) | 有效 RPS |
|---|---|---:|---:|---:|---:|---:|---:|
| 串行 | 固定 | 90 / 90 | 0 | 0 | 451.951 / 570.92 / 601.431 | — | — |
| 串行 | 去填充+复核 | 90 / 90 | 0 | 1 | 197.696 / 413.318 / 551.667 | — | — |
| 2 RPS | 固定 | 91 / 121 | 30 | 0 | 488 / 587 / 678 | 33 | 1.517 |
| 2 RPS | 去填充+复核 | 119 / 121 | 2 | 2 | 252 / 471 / 527 | 21 | 1.983 |

| token | 串行固定 p95 (ms) | 串行保护 p95 (ms) | 并发固定成功 / 发出 | 并发保护成功 / 发出 |
|---|---:|---:|---:|---:|
| 9–39 | 585.984 | 177.906 | 30 / 40 | 40 / 40 |
| 96–131 | 569.085 | 275.928 | 29 / 41 | 39 / 41 |
| 192–211 | 570.429 | 436.168 | 32 / 40 | 40 / 40 |

## 并发阶段 CPU

| 路径 | 测量墙钟 (s) | Python CPU (s) | Java CPU (s) | MySQL CPU (s) | 总 CPU 秒 / 成功请求 |
|---|---:|---:|---:|---:|---:|
| 固定 | 60.498 | 84.073 | 3.510 | 0.870 | 0.972 |
| 去填充+复核 | 60.377 | 57.929 | 3.570 | 0.860 | 0.524 |

测量窗口覆盖 run_load 调用，包括 k6 启动、完成在途请求及解析日志。Python 用 process_time（含 worker 和本进程驱动开销，不含 k6 子进程），Java、MySQL 从各自 /proc/PID/stat 的 utime+stime 取差。总 CPU 秒包含失败请求和后台开销，除以成功数是本轮交付单位成本，不等于单次推理耗时或主机利用率。

## 如何解释这次变化

90 对串行结果的歌曲、片段顺序及区间一致，包含并发成功样本的最大分数差为 6.062e-7。串行编码 p95 从 549.547 降到 399.019 ms；192–211 token 的 Java p95 仍为 436.168 ms。CPU 时间可以超过墙钟时间，因为模型使用两条线程。

并发 242 次请求，全部能关联到 RPC 和 worker；32 次失败都是未获许可的 503，无 429、超时或丢弃迭代。保护路径下两次复核均为同一 13 token 法语短句（i=12、102），耗时 527、587 ms；随后 i=13、103 都被拒绝。串行这条输入固定耗时 585.984 ms，保护路径 551.667 ms。这里记录的是发起顺序及实际忙拒绝，不足以确定只要排队多少毫秒就能解决。并发保护路径编码 p95 为 430.415 ms，检索阶段 p95 为 0.516 ms，提示应优先关注编码和准入；该判断只适用于两曲小库。

去填充、等待及缓存均维持默认关闭。下一步用相同混合计划对照有限等待能否减少拒绝，记录等待、长尾、超时和撤权，不能只看成功率。仍需 070 授权扩库和独立压力机多轮长测；本轮没有证明 300 ms 目标、容量上限或语义质量。

## 复现

先运行 `python3 bench/discovery/verify_guarded.py`。只需仓库和 Python 标准库，校验 CSV 与短句摘要、CP4 对齐、顺序覆盖、分组、成功失败、延迟分位数、复核次数和误差。CSV 不含完整响应、用户信息或请求标识，关联和结果核验在私有运行中进行；公开导出无法重建原始响应或单独证明进程 CPU 用量。

私有实跑：Linux x86_64，独立 B clone；使用 [068](MUS-068.md) 已授权的本地模型、缓存、素材及 venv。工具版本与 [CP3](MUS-071-CP3.json) 中 tools_sha256 相同。仅在**全新** B 环境执行 setup 与 init-db。若已有状态，先确认数据与目录对应，不能覆盖；已完成建库时仅执行末尾 run，改用新运行名。保留 3308、8081、8091 回环端口。

```bash
umask 077
export D="$PWD/.local/b/mus071" P="$PWD/.local/b/mus068/venv/bin/python"
export ASSETS="$PWD/.local/b/mus068/assets"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
"$P" scripts/prepare_discovery_assets.py --slot b --verify-only --output "$ASSETS"
python3 scripts/restore_discovery_b.py setup
# 仅用于从空槽复现已校验工具的版本；下载后先核验摘要再解压
python3 - <<'PY'
import hashlib, json, os, subprocess
from pathlib import Path
d = Path(os.environ['D'])
tools = json.load(open('docs/verification/MUS-071-CP3.json'))['tools_sha256']
urls = {
    "jdk.tar.gz": "https://corretto.aws/downloads/resources/17.0.21.1.2/amazon-corretto-17.0.21.1.2-linux-x64.tar.gz",
    "aio.deb": "https://deb.debian.org/debian/pool/main/liba/libaio/libaio1_0.3.113-4_amd64.deb",
    "mecab.deb": "https://deb.debian.org/debian/pool/main/m/mecab/libmecab2_0.996-14+b14_amd64.deb",
    "mysql-community-server-core.deb": "https://repo.mysql.com/apt/debian/pool/mysql-8.0/m/mysql-community/mysql-community-server-core_8.0.46-1debian12_amd64.deb",
    "mysql-community-client-core.deb": "https://repo.mysql.com/apt/debian/pool/mysql-8.0/m/mysql-community/mysql-community-client-core_8.0.46-1debian12_amd64.deb",
    "mysql-community-client-plugins.deb": "https://repo.mysql.com/apt/debian/pool/mysql-8.0/m/mysql-community/mysql-community-client-plugins_8.0.46-1debian12_amd64.deb",
    "k6.tar.gz": "https://github.com/grafana/k6/releases/download/v0.57.0/k6-v0.57.0-linux-amd64.tar.gz"
}
for name,url in urls.items():
    f = d/name
    if not f.exists():
        subprocess.run(['curl','-fsSL',url,'-o',str(f)],check=True)
    if f.is_symlink() or hashlib.sha256(f.read_bytes()).hexdigest() != tools[name]:
        raise ValueError(name)
(d/'jdk').mkdir()
(d/'mysql').mkdir()
for name in urls:
    if name.endswith('.deb'):
        subprocess.run(['dpkg-deb','-x',d/name,d/'mysql'],check=True)
subprocess.run(['tar','-xzf',d/'jdk.tar.gz','-C',d/'jdk','--strip-components=1'],check=True)
subprocess.run(['tar','-xzf',d/'k6.tar.gz','-C',d,'--strip-components=1','k6-v0.57.0-linux-amd64/k6'],check=True)
PY
# 本轮网络环境使用平台 CA；普通环境可直接按 CP1 运行 Maven
printf 'ca_certificate = %s\n' "$SSL_CERT_FILE" > "$D/wgetrc"
WGETRC="$D/wgetrc" python3 scripts/maven_local.py --slot b --java-home "$D/jdk" -- -B -ntp -DskipTests package
python3 scripts/restore_discovery_b.py init-db --run init-01
"$P" scripts/restore_discovery_b.py bind --run bind-01
"$P" scripts/build_discovery_index.py --slot b --catalog "$D/bound/catalog.json" --audio-root "$D/bound" --checkpoint "$ASSETS/model/music_audioset_epoch_15_esc_90.14.pt" --offline-cache "$ASSETS/hf-cache" --output "$D/index-01" --index-version mus071-real-01 --batch-size 2
"$P" bench/discovery/test_mixed.py
"$P" bench/discovery/test_probe.py
"$P" bench/discovery/test_padding.py
"$P" scripts/test_real_discovery_catalog.py
"$P" scripts/test_discovery.py
"$P" scripts/test_discovery_cache.py
node --check bench/discovery/search.js
node bench/discovery/test_stable.js
"$P" scripts/restore_discovery_b.py run --run guard-01 -- "$P" bench/discovery/guarded_probe.py
```

## 验证、失败与限制

- Debian 13 Linux 6.18.64 x86_64，AMD EPYC 9V74，9 个可见逻辑 CPU、9967 MiB 可见内存，非独享。Corretto 17.0.21.1+2、Maven 3.9.9、MySQL Community 8.0.46、k6 0.57.0。Torch 2 线程，OMP/MKL 2、OpenBLAS 1，CP4 相同 CLAP A CPU FP32、RoBERTa 和预处理版本。实际工具及版本依据见 JSON。
- Python 3+4+2+5+21+6 = 41 项通过。Node 24.24.0 不接受 --experimental-default-type=module，去掉该参数后语法和稳定序列化测试均成功。Maven 构建 58.476 秒成功，仍有 Druid 旧描述符警告，未跑 Java 单测。SDK 初始化消息同 CP4，完整检查点严格加载通过。命令行分支推送失败 exit 128，通过 GitHub 连接核对树和父提交后更新。
- guard-01 成功退出，3308、8081、8091 关闭。公开复算通过；对临时副本分别注入分数超限、非有限耗时、串行错误状态、重复序号、错误长度分组和虚假复核，更新样本摘要后仍全部被拒绝。复算只检查 CPU 数据结构与合理范围，无法从 HTTP 记录推回进程计数。
- 每档仅一次、顺序固定、同机施压。无整曲负载对照、外部压力机、浏览器、撤权复测、云部署或人评；结果不能作为通用性能保证。
