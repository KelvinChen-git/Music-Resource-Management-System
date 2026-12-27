# Account B — MUS-071 CP3：首次查询去填充

- 任务／owner：MUS-071 CP3 review，阶段 in_progress。B 持续负责开发、验证、集成、发布及唯一 STATUS（MUS-067-B revision1）。A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-071-encoding-cache，base 405f9777e5ecc89067d315f3db3dd38b5de37b07。实现及建库 15815c63160cac979b37a6d485ab2def8347e63d，配对 009408bc65df690645460fa1f167ced4cf3f1ca2，负载 b16202e6b465c3a87185bcdaefa9bb7eebed92ce。最终交付 SHA 为本次 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed 73f8098baa6050c1d227a1556fd30a1f6fca7d0b。
- 修改：services/audio-search/discovery_index.py、discovery_server.py、scripts/test_discovery_build.py、bench/discovery 下 cache_probe.py、padding_probe.py、padding_load.py、test_padding.py、verify_padding.py；README、CONTRACTS、STATUS、本 latest、verification/MUS-071-CP3.md/.json/.csv 及 -load.csv。
- 接口：内部真实 worker 可选 --trim-text-padding，默认关闭。全量 token、mask 及填充先按原契约校验，仅省略右侧填充的模型计算。浏览器 API、权限、UI、模型参数、数据库、锁与索引格式不变。
- 验证：maven_local.py -DskipTests package 成功；Python 25+17+6+2+4+3=57 项，真实接口 28 项通过。MySQL 8.0.46 独立库重新上传、审核与绑定，CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus071-real-01，manifest 3c545795fbcd32791b31dc8be84b8d748f236447df088af3278148455a45be4e。构建 51.688s。
- restore_discovery_b.py run 执行 padding_probe.py、padding_load.py；verify_padding.py 复算通过。两首开发录音、74 个片段，缓存及等待关闭。200 条短描述配对 Java p95 449.451 → 101.008 ms；含边界和中文共 207 对，排名和片段区间一致。同机 k6 2 RPS 各 60s，固定长度成功 107/121（14 次 busy）、去填充 121/121，成功 p95 571 → 115 ms。仅限本轮短输入，不代表正式容量。257 token 两次拒绝，最大向量分量差 3.84e-7，最大分数差 8.38e-7；256 token 单例未加速。完整命令及失败见 docs/verification/MUS-071-CP3.md。
- 未执行／下一步：未重跑 Java 单测、浏览器、独立压力机、人评、训练或部署。下一步多语言长输入与近分候选验证、070 授权扩库及长测，再评估默认启用。
- 发布／占用：自启服务停止。先任务分支再 B feed，分别回读后释放 CP3 实施文件，B 保留唯一台账。不推 main 或合并。
