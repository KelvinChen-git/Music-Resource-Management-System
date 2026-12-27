# Account B — MUS-071 CP2：首次输入、重复输入与有限等待

- 任务／owner：MUS-071 CP2 review，阶段 in_progress。B 持续负责开发、验证、集成、发布及唯一 STATUS（MUS-067-B revision1）。A 暂停，用户决定最终合并。
- 分支／基础／交付：codex/MUS-071-encoding-cache，base cd3370d204f0e58af88471a41a1237c1f23f3129。实现和建库 e1298fa0bf032a7c6a84a9519d9b7ac4e394f6d1；首版驱动 2d36504e4a376b43198f72d766b5a977e7a8955d；有效驱动 5dcfe74dbf5faa044137f56e4e4acf0dd825cf42；重叠证据 765cfebb6589ebd4cd344b688acc42ebdb5e5cf9。最终交付以本次 handoff.json 的 source_sha 为准。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed c30001b6aed5fa9f9999f69681bcf4aeb3048113。
- 修改：services/audio-search/discovery_server.py、scripts/test_discovery.py、bench/discovery 下 cache_probe.py、search.js、load200.json、mixed_probe.py、mixed_report.py、test_mixed.py、contention.py、stable.js、test_stable.js；README、CONTRACTS、STATUS、本 latest、verification/MUS-071-CP2.md/.json/.csv 及 -overlap.json。
- 内部接口：worker --admission-wait-ms 0..500，默认 0，最多 1 个等待者，满员或超时维持 busy 503。单个执行许可、媒体权限、Java 返回前复核、浏览器 API、索引格式、依赖及 schema 不变。
- 验证：maven_local.py -DskipTests package 成功；Python test_discovery 17、test_discovery_cache 6、test_probe 4、test_mixed 3 和 k6 test_stable.js 通过。恢复 B 独立 MySQL 8.0.46 后重新上传审核、真实 ID 1/2 绑定。CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus071-real-01，manifest 6ff974f625dcc1cf75880b5c077648e9034a9d218d72912e79d8d1d23375c87b。构建 59.352s。
- restore_discovery_b.py run 执行 contention.py / mixed_probe.py，mixed_report.py 导出及复算通过。真实两曲、74 片段，同机 k6 1 RPS、200 条工程描述，324/324 成功，首次组 182/182、p95 574 ms；混合两组 61 对结果一致。独立重叠实验后到请求：立即拒绝成功 0/12，等待上限 500 ms 成功 11/12，成功 p95 545.506 ms。仍未达 300 ms，等待位和文本缓存默认关闭。首轮 mixed-01 因 k6 对象字段序列化顺序导致摘要不稳定，剔除整轮，修复后重跑 mixed-02。命令、证据及限制见 docs/verification/MUS-071-CP2.md。
- 未执行／下一步：未跑 Java 单测、UI、人评、训练、独立压力机长测或云部署；不能推断生产容量。继续测量完整文本编码成本，严格比对向量、排序和片段。同作者两曲仅开发用途，070 授权扩库未完成。
- 发布／占用：自启服务已停止。先任务分支再 collab/account-b，分别核验，回读后释放 CP2 实施文件，B 保留唯一台账。不推 main 或合并。
