# MUS-074-A · 20 首开发录音的检索一致性

本轮在 A 的 Mac 上用已有的 20 首 Incompetech 开发录音验证私有 Python 检索服务。20 首均出自同一作者。B 在 Linux 上验过的两首曲目和本次样本分开记录。B 继续负责集成与唯一台账。

## 验证了什么

- [准备工具](../../scripts/prepare_discovery_dev20.py)固定 MUS-032 清单和 MUS-033 历史导入记录的摘要，按来源逐首检查完整下载、范围读取、文件内容、许可记录和来源快照。全部通过后才生成可用目录清单。历史导入 ID 仅用于关联数据，当前 Java 审核和用户权限仍须实时核验。
- 真实 CLAP A，CPU FP32，保持 `clap-A-fae3e9c0-identity-fulltext256-v1`。20 首逐一解码到实际末尾，共 3,169,945 毫秒，得到 624 个片段和 20 个整曲向量。首次构建 66.923 秒，编码 166 批。使用同一任务目录和新输出目录重建耗时 13.337 秒，复用 166 批，新编码 0 批。两次的向量、清单、构建证明分别逐字节相同。这里复用的是完整任务的检查点，未模拟进程中断。
- [真实 HTTP 检查](../../scripts/verify_discovery_runtime.py)通过 189 项断言。重新打开索引、重读录音并检查 PCM，三个固定查询分别编码 8、9、100 个有效 token，全部保留。两个检索模式各返回 20 首，按独立点积核对排序、分数，以及片段范围和互不重叠。无凭据、空白名单、单曲白名单、内容变更、版本错误、超 256 token 均符合预期。服务已停止。六次有效整库请求的内部编码耗时 57.70–63.78 毫秒，检索耗时 0.45–0.91 毫秒，样本不足以推断部署端到端 P95。
- [历史回放](../../scripts/verify_discovery_dev20.py)读取 [MUS-035 固定产物摘要](MUS-035-results.json)，按内容和起止时间从旧 40 首中对齐本批 20 首，保留 624 个窗口。用历史文字与音频向量独立重算这 20 首的期望结果，再用当前真实模型重编码 8 条开发描述，直接调用 worker 的检索函数。整曲和片段两模式共 16 份完整排序一致，320 个返回位置的首选片段起止时间全部一致。向量分量最大绝对差 3.004e-8 以内，曲目和首选片段分数最大绝对差 1.180e-7 以内，容差 1e-6。没有拿旧 40 首的前五名与新 20 首直接比较。
- [合成回归测试](../../scripts/test_discovery_dev20.py)新增 8 项。首次测试用例误将 A 目录内的路径当成越界，修正为 B 路径后 8 项通过。完整 Python 套件 93 项通过，无跳过。实际重复准备目录、重复构建到已有输出都返回 FileExistsError，原清单和索引摘要未变。

这些检查验证实现的一致性。未读取封存判断，未训练、修改模型或测量语义质量。没有上传录音或启用新索引，未连接线上数据库。A 缺 B 私有 Linux 发布指针和部署环境，真实 Java/Vue 鉴权、试听撤权及发布回退告警在本批上仍未复验，后续由 B 依照[操作手册](../operations/discovery.md#发布后检查与告警)核验。

## 复验条件

初始制备和建库使用干净源码 `a64752f3b7473cee7080f80c9d7f005aa6586ed4`。加固文件大小、重复来源检查和错误输出后重新制备，目录内容一致。回放源码 `594f716ce908ae62b6816bcb93c283b29b2a38b0`。Python 3.12.10，NumPy 1.26.4，PyTorch 2.6.0，Transformers 4.51.3，laion-clap 1.1.7。加载基础 RoBERTa 时有 pooler 初始化提示，随后完整 CLAP 检查点严格加载无缺失或多余键。

从仓库根目录在现有离线模型环境运行。须已有 A 私有的 MUS-032、033、035 输入，另在新目录备好固定权重与离线缓存副本。下面以首次运行的目录名示例，复跑更换目录且保留原产物。Git 不含这些输入。仅运行合成测试时不需要私有文件。

```bash
set -e
D=.local/a/mus074/dev20
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_CACHE="$PWD/$D/cache"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
model=(--checkpoint "$D/weights/music_audioset_epoch_15_esc_90.14.pt" --offline-cache "$D/cache")
inputs=(--slot a --audio-root "$D/music" --catalog "$D/music/catalog.json" "${model[@]}")
python scripts/prepare_discovery_dev20.py --output "$D/music"
build=(python scripts/build_discovery_index.py "${inputs[@]}" --index-version mus074-a-dev20-v1 --batch-size 4 --job "$D/job")
"${build[@]}" --output "$D/index-01"
python scripts/verify_discovery_runtime.py "${inputs[@]}" --index "$D/index-01/manifest.json" --output "$D/verify-01"
"${build[@]}" --output "$D/index-02"
for file in features.npz manifest.json build-proof.json
do
  cmp "$D/index-01/$file" "$D/index-02/$file"
done
python scripts/verify_discovery_dev20.py "${model[@]}" --index "$D/index-01/manifest.json"
```

本机运行回归时使用已有 FFmpeg，将临时目录放在已忽略的实际路径中，避免 macOS 临时目录的符号链接。

```bash
mkdir -p .local/a/mus074
TMPDIR="$PWD/.local/a/mus074" python scripts/ci_checks.py python
```

## 本次私有产物 SHA-256

| 文件 | 摘要 |
|---|---|
| music/catalog.json | `dc978a4b9a0b68035e9fce0d5b7501276f7727f7f61d8cc01dedbc6a4da24684` |
| index-01/features.npz | `6fd0edadc8c460fa8de28ab66374e9a994b5e96ff1e736006977b89def764613` |
| index-01/manifest.json | `0fd064d467395809f4f393dd509384d5e23518a9d32a16aa1d079704551d046a` |
| index-01/build-proof.json | `1a06e7ddb4089ef094d333cfdae164bdddb3583c347dbd229ab6f1d4c81ea5c0` |
| verify-01/result.json | `8a85bb7220af320c5f16d3c962851226eaa91b406cdd543d4294cf0390153cd9` |
