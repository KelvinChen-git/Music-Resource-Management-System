# Account B — MUS-071 CP6：有限等待和等待期间撤权

- 任务／owner：MUS-071 CP6 review，阶段 in_progress。B 继续负责开发、集成、验证、发布及唯一 STATUS（MUS-067-B revision1），A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-071-encoding-cache，base 5d68ceb44a25a505af2876bc5b1040d6b7216568。实现 47110865ff49fbf92c50ff0379abb63eebeda8d4，初版驱动 44b90e9，正式驱动及复验建库 983670bf852489c2f86fcf7498e4bf6d3b98dd72，复验证据 7a224a7bc38e50d3827143bb5539ab693d26eeb7。交付 SHA 见 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed 15f32df2874653256601d1c2a8be290fe81f5687。
- 修改：services/audio-search/discovery_server.py、scripts/test_discovery.py、bench/discovery 下 admission_probe.py、verify_admission.py；README、CONTRACTS、STATUS、本 latest、verification/MUS-071-CP6.md/.json/.csv。
- 接口：内部 worker 新增 admission_outcome，记录直接进入、等待后进入、不等待拒绝、满位、等待超时。单等待位上限仍 500 ms，默认 0。浏览器 API、权限、索引格式、数据库与依赖不变。
- 数据：独立 MySQL 8.0.46 重做上传、审核、绑定。两首授权开发录音，74 窗，CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus071-real-01，复验 manifest 659e6e511622546cdbe7002408231c442b353d0cc212f5598f6ad5ab27d3a4a4。
- 验证：maven_local.py -DskipTests package 通过，DiscoveryHttpTest 13 项通过，0 跳过；Python 66 项通过。admit-01 在首轮统计误用轮次名而失败；修正后 admit-02 完成，CLI 发布 128 后云端重置，原始逐次记录丢失。旧汇总另列，已用 restore_discovery_b.py run --run admit-03 完整复验，verify_admission.py 复算通过。详细命令与失败见 docs/verification/MUS-071-CP6.md。
- 两首开发录音、74 窗，去填充加复核，同机 2 RPS、四轮各 60 秒。复验 0 / 150 ms 等待上限分别成功 230/241、241/242，503 为 11、1；成功 p95 为 541、485 ms。两次运行均减少拒绝，但上次 p95 从 526 升至 580 ms，维持默认 0 ms。等待中撤权只返回可见歌曲，原试听 404、恢复 206。
- 未执行／下一步：未跑 Java 全套、Vue/浏览器、独立压力机、云部署、训练或人评。070 授权扩库、独立长测和延迟目标仍待验证；先验证导入回执和中断恢复，再做索引版本切换与回滚。
- 发布／占用：自启服务停止；任务分支和 B feed 分别回读后释放 CP6 实施文件，B 保留唯一台账。未推 main、未合并。
