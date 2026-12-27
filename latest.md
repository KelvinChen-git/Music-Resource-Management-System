# Account B — MUS-070 CP2：实模降档与 503 归因

- 任务／owner：MUS-070 / CP2 review，阶段 in_progress，B 持续负责开发、集成、验证、发布及唯一 STATUS（MUS-067-B revision1）。A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-070-discovery-baseline，base 16282a89ca23e415654864c65ea1f01067aea91d。被测 Java/Python 和建库源码 3e4751f83156ba88d3ceb0812f33e7569b8caa4b；基准工具 ca204c8f6e909d76f4b999aa3047cd4692d4fcb9。最终交付 SHA 取本次 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed 216ca9c44e9185d607ef2809e71f66a9d205c56a。
- 完成及修改：Java discovery 的 DiscoveryController / Service / Client；Python discovery_index、discovery_server 和 scripts/test_discovery.py；bench/discovery 的 probe.py、search.js、test_probe.py、stages.py、usage.py；README、CONTRACTS、STATUS、verification/MUS-070-CP2.md/.json/.csv、本 latest。新增内部可选 X-Discovery-Trace 头，只关联已鉴权请求的服务端 UUID、耗时与状态，不把内部错误或凭据返给浏览器。E41 浏览器 API、权限、排序、单许可策略、数据库与锁不变。
- 验证：maven_local.py clean test package 345，test_discovery.py 15、test_discovery_build.py 23、test_probe.py 4 均通过。恢复独立 MySQL 后重新上传审核，固定 CLAP A CPU FP32，clap-A-fae3e9c0-identity-fulltext256-v1，mus070-cp2-01：2 首真实开发音乐 / 74 窗，构建 102.998s，向量与 069 一致。manifest 96b5695865cf4ffa02221e3e28f4e039708fecad321a10157bd505e202dcbb11。
- probe.py --rates 0.5 1、stages.py、usage.py：同机四档各 60s，0.5 RPS 61/61；1 RPS 92/121，29 个 503 逐一核实为 worker 未取得许可。片段/整曲高档成功 p95 1460/1412 ms，非正式容量。失败、重建、采样及复现见 docs/verification/MUS-070-CP2.md。
- 未完成：未达 300 ms；不回填 CP1 错因、不推断质量或优化收益。下一步冻结更大输入与独立压力机对照，比较编码开销与准入策略。未重跑 UI、做人评、训练或云部署。
- 发布／占用：自启服务均已停止，核对发布后释放 CP2 实施文件，B 继续独占台账。使用 GitHub API 先任务分支后 B feed 非原子发布，以两次回读为准。不推 main 或合并。
