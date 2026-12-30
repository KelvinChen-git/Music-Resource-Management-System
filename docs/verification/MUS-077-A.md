# MUS-077-A · 通过短音频查找音乐

独立分支 `codex/MUS-077-a-query-audio`，基线 `477b1d0454504b7d419a5f60b8259d163993d206`。先在 `e0e225d` 发布[B2 扩展提案](../CONTRACTS.md#mus-077-a--临时音频查询独立分支待-b-集成)，A feed 为 `4760272ee72c4cd72ba286029ef03dd371a6a1a1`。初始实现 `439e72b`，解码修复及实测代码 `e2be9a216477a99af1e152825a89754a8a8ed04b`，额外回归测试 `6ce290d`。B 保留集成及台账职责。

## 入口和数据处理

- [曲库检索面板](../../web/src/components/DiscoverySearch.vue)点击「上传音频找相似」，选取 1–30 秒、最多 10 MiB 的 MP3 或 WAV。编码完成后自动搜索并可直接试听。可更换片段，或返回文字搜索。「停止等待」终止浏览器等待，已接收的后台任务仍会完成并按时过期。
- [前端](../../web/src/utils/queryAudio.js)仅发送固定文件名 query.mp3 或 query.wav。原文件名只在本机页面显示。任务编号由服务端生成，浏览器不能提交向量。账号切换、卸载或过期的异步结果不得覆盖新会话。
- [Java 任务存储](../../music/src/main/java/com/taffy/music/discovery/AudioQueryStore.java)单进程内存管理。每账号同时 1 个编码任务，最多 32 条未过期记录，含失败记录。全局 1 个编码线程，等候位 3 个，最多 1024 条记录，超额 429。编码结束后清空任务中的音频缓冲区，不创建曲库资源、持久化音频或更新索引。HTTP 服务器的 multipart 解析仍可能产生请求级临时文件。
- Java 受理后返回 HTTP 202。解码错误通过 failed 状态告知。状态和搜索均检查登录、锁定、所有权和有效期。24 小时从提交开始计算，到期即不可用，后台每分钟清理过期记录，重启即失效。24 小时边界用可控时钟验证。没有跨进程共享存储。
- [私有 worker](../../services/audio-search/discovery_server.py)使用与文字查询相同的鉴权和并发许可。[解码](../../services/audio-search/discovery_audio.py)检验实际格式、声道、采样率、样本数、非有限值与全静音。统一为 48 kHz 单声道，10 秒窗、5 秒步长、尾段右补零，分批 CLAP A 编码后取单位向量均值再归一化。模型和索引版本须匹配，媒体继续经 Java 检验。未修改模型、启动配置、数据表和依赖锁。

## 实测方法与结果

[实测脚本](../../scripts/dev20_audio_checks.py)在 A 本机隔离库中取 20 首已授权的单作者开发录音，每首固定取 5–15 秒的一个已有窗口。对同一份解码样本，分别在内存中生成 48 kHz 单声道浮点 WAV 以及 soundfile 0.13.1 默认设置的 MP3。两组各用一个测试账号上传，互相验证无权读取和搜索。测试片段未写入仓库。

| 片段模式 | 来源曲第一 | 来源曲前五 | 来源曲第一且最佳片段从第 5 秒开始 |
|---|---:|---:|---:|
| WAV | 20/20 | 20/20 | 20/20 |
| MP3 | 15/20 | 20/20 | 11/20 |

第一轮 run-01 的已知 MP3 窗口未排第一，原断言失败。对照发现部分 MP3 在连续分块解码时出现样本偏差，改用实际采样率分配最多 30 秒加一个采样点的缓冲区，一次读到上限或实际末尾。对这 20 个 MP3 样本逐一与 soundfile 一次性读取比较，解码结果一致。第二首录音的 MP3 在修复后仍排第三，未排除该失败样本。原始两例扩为全部 20 首的成对对照，保留 WAV 已知时间段断言，单独报告 MP3 命中情况。

run-02 在新库完整通过。40 次上传各做片段和整曲查询，直接调用私有编码接口重算向量，再对已有索引单独做点积和排序。80 份排名、1600 个结果位置的分数、首选片段编号和分数一致，分数绝对容差 1e-6。此项验证向量查询实现。上表仅测已知窗口再编码后的来源检索，不能推断听感相似度、通用识曲率、其他码率或任意时间偏移下的表现。MP3 定位仍有改进空间。

- 匿名上传 401，不支持后缀 415，超 10 MiB 上传 413，损坏文件进入 failed，引用失败任务 409，跨账号状态和搜索 404。Java 测试另覆盖账号锁定、队列限额、到期失效、模型版本及向量校验。
- [浏览器](../../scripts/dev20_browser.cjs)共 15 项记录通过，包含真实文件选择、上传 WAV、查询及底栏试听。原文字、库内参考、撤权、补位和账号切换均通过。MP3 经真实 Java 与 Python 接口验证，未另做浏览器 MP3 上传。
- Java 默认和显式选择各 358 项，前端 95 项，Python 114 项，本地全部通过且无跳过。Java 两种选择不重复计数。前端构建有包大小告警，Maven 有既存 Druid 传递依赖路径提示。分支不在现有托管 push 触发清单中，未运行托管 CI 或 B 的 Linux 部署。无正式负载或人评结论。
- run-02 构建复用 166 批，索引有 20 首、624 窗。result.json 的 SHA-256 为 `e11178bef84a28a794c15aba3ba3e4e8820fe17d69947c05c833380572284bc5`，向量文件摘要为 `6fd0edadc8c460fa8de28ab66374e9a994b5e96ff1e736006977b89def764613`，与 075/076 相同。临时服务均已停止。

## 复验

需具备 [MUS-075-A 的私有输入和工具](MUS-075-A.md#复验)，包括 075 目录的 Playwright Core、Chrome、离线模型和缓存、JDK 17、MySQL 8、Node 22、Python 3.12 环境与 FFmpeg。使用仓库根目录，保留已有结果并选择新的 run- 目录。示例沿用本机版本，若在新环境先安装前端锁定依赖。

```bash
set -e
umask 077
D="$PWD/.local/a/mus077"
mkdir -p "$D"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_CACHE="$PWD/.local/a/mus074/dev20/cache"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
(cd music && sh ./mvnw -B -ntp package)
(cd web && npm run build -- --outDir "$D/dist")
python scripts/verify_dev20_stack.py --upload --output "$D/run-03"
(cd music && sh ./mvnw -B -ntp test)
python scripts/ci_checks.py java
(cd music && sh ./mvnw -B -ntp -Dtest='*Test' test)
python scripts/ci_checks.py java
python scripts/ci_checks.py web
TMPDIR="$D" python scripts/ci_checks.py python
git diff --check 477b1d0
```

集成顺序为 Python worker、Java、Vue。多人并发环境需另验任务排队和内存上限。下一步宜固定多种编码参数、片段偏移和更多独立作者，测量压缩引起的排序和时间变化。
