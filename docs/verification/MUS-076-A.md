# MUS-076-A · 库内歌曲找相似

独立分支 `codex/MUS-076-a-reference-track`，基线 `ec80b5f47220a31a7cc41dcf0f696d82faf7f10d`。先在 `8f51c1a` 补充[库内参考曲契约](../CONTRACTS.md#mus-076-a--库内参考曲检索独立分支待-b-集成)，通过 A 交接入口 `6004a241e6c46e51e60fea8a7064fa02a0dde352` 通知 B 协调。功能提交 `4dc6c30`，最终实测提交 `42e2cfdfba16ceff9ddad66b5628cdfa3111dddc`。用户授权 A 独立开发，B 保留集成与台账职责。本次仅在 A 本机隔离环境验证，未在 B 环境或 main 启用。

## 从哪里使用

在曲库页点击自己已审核的歌曲标题，打开详情后选择「找相似」。也可以从文字搜索结果直接点击「找相似」。支持从新结果继续换参考曲。切换匹配方式、分类或标签后按「查找相似歌曲」。点「返回文字搜索」可取回此前输入的描述。退出账号清除搜索与试听状态。

参考曲必须已审核、可读且有匹配的索引内容。只提交字符串编号，不传媒体位置。曲库详情沿用原有列表权限，听众没有上传时个人列表可以为空。任意短音频上传、哼唱识别和新的模型训练均不在本步范围内。

## 如何计算和校验

- [Vue 检索面板](../../web/src/components/DiscoverySearch.vue)与[歌曲详情](../../web/src/views/SonoraLibrary.vue)共用一套搜索和片段播放器。大整数编号保持字符串，拒绝已损失精度的数值。进入新查询时停止旧片段并取消上一次请求。
- [Java 搜索服务](../../music/src/main/java/com/taffy/music/discovery/DiscoveryService.java)独立于结果筛选条件核对参考曲。请求前和返回前分别检查账号、审核、删除、上传、路径、字节数和实际文件摘要。选曲和使用结果期间仍按现有规则检查目标权限。文件重新核验会产生本机读取开销，未测大文件并发延迟。
- [Python 检索](../../services/audio-search/discovery_index.py)核对索引版本和参考曲的 ID、MD5、字节数及 SHA-256。参考曲使用已有整曲向量，直接与候选整曲或各片段做点积。片段模式取每首的最大片段分数，整曲模式也提供试听位置。先排除参考曲和相同内容，再按分数及数字 ID 排序。沿用现有最多三段、时间不重叠的试听规则。索引缺失或过期返回 409，参考曲当前不可见返回 404。权限以 Java 为准。
- 示例请求为 `POST /api/discovery/search`，沿用登录鉴权和结果格式。

```json
{"query":{"kind":"audio","reference_track_id":"17"},"retrieval_mode":"segment","top_k":10}
```

## 真实音乐验证

使用 [MUS-075-A](MUS-075-A.md) 的 20 首授权开发录音，在全新临时 MySQL 中经 Java 上传与审核，回环 HTTP 启动真实 CLAP A、Java 和 Vue 生产构建。没有修改日常数据库或使用封存判断。

| 检查 | 结果 |
|---|---|
| 索引 | 20 首，624 窗，向量文件与 MUS-075-A 逐字节相同 |
| 双模式全量对照 | 20 首逐一作为参考，2 种模式各查询 20 次。每次请求 20 首，返回另外 19 首，无重复或自身 |
| 结果核验 | 40 份完整排序一致。760 个返回位置的曲目分数、首选片段分数及编号通过独立点积对照，分数绝对误差至多 1e-6 |
| 权限与过滤 | 匿名请求 401，筛选无候选为空，管理员拒绝参考曲后普通用户与管理员均收到 404，重新批准后恢复 10 首 |
| 浏览器 | 13 项记录通过。含双模式从结果搜索、底栏试听、切回原文字、切换账号后由上传者从曲库详情搜索，以及原文字检索和试听撤权回归 |
| 本机回归 | Java 默认和显式各 351 项，前端 91 项，Python 105 项，均无失败和跳过。两次 Java 选择相同 |

[独立复算程序](../../scripts/verify_dev20_stack.py)和[浏览器脚本](../../scripts/dev20_browser.cjs)都不向 Git 导出私有媒体、账号、令牌或原始检索内容。首次 run-01 完成真实编码 166 批和接口对照，浏览器测试在听众的空个人曲库等待歌曲超时。改为听众验证结果入口、退出后切换上传者验证详情入口，保留原列表权限。run-02 在干净提交、新数据库中完整通过，复用全部 166 批，临时服务已停止且监听端口已检查。run-02 的 result.json SHA-256 为 `67eb80b24e848535cf17f0fce78e1cbac45672ddd1cfa5a9b92f7edb661a7e5b`。

单元测试另覆盖同长度替换、搜索中撤权、重复音频排除、无效或混合字段、过期引用、无候选和大整数 ID。真实样本来自同一作者。此次验证算法实现和权限行为，未评价听感相似度、检索准确率、正式容量或线上 P95。

## 复验

从项目根目录运行。先具备 [MUS-075-A 的环境和私有输入](MUS-075-A.md#复验)，包括 075 目录的 Playwright Core、本机 Chrome、私有模型环境、JDK 17、Node 22、MySQL 8 和 FFmpeg。输出目录必须是新的 A 私有 run- 目录，演示脚本只使用临时库。示例使用 run-03。

```bash
set -e
umask 077
D="$PWD/.local/a/mus076"
mkdir -p "$D"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_CACHE="$PWD/.local/a/mus074/dev20/cache"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
(cd music && sh ./mvnw -B -ntp package)
(cd web && npm run build -- --outDir "$D/dist")
python scripts/verify_dev20_stack.py --reference --output "$D/run-03"
(cd music && sh ./mvnw -B -ntp test)
python scripts/ci_checks.py java
(cd music && sh ./mvnw -B -ntp -Dtest='*Test' test)
python scripts/ci_checks.py java
python scripts/ci_checks.py web
TMPDIR="$D" python scripts/ci_checks.py python
git diff --check ec80b5f
```

本次本地构建成功，仍有 Druid 传递依赖的旧 JDK 路径提示与前端包大小告警。本分支不在现有 GitHub Actions 推送触发清单中，未计入托管验证。B 集成时需协调 Python、Java、Vue 版本，先使私有 worker 支持新请求，再启用调用方。没有新增启动参数、数据库迁移、依赖或模型版本。
