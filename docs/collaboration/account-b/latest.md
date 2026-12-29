# Account B — MUS-072：真实恢复与回退

- 任务／owner：MUS-072 review，B 开发、集成、验证、发布和唯一 STATUS（MUS-067-B revision1），A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-072-recovery，base c25264432b6b7e63221c596f69fcbc05ca6a2982。检查点 17fd0a97b990dd13b1606beedef8d291a1c2a5d0，回退 56deb7312d6330ddc49a33a4fe670ccbd1f80ba9，交付 SHA 见 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed ece8f1655cb43dcbde7a5c82b0c162c78a11be3d。
- 修改：services/audio-search/{discovery_build,discovery_job,discovery_server}.py，scripts/{build_discovery_index,restore_discovery_b,discovery_release,drill_discovery_build,drill_discovery_release,test_discovery_build,test_discovery_release}.py，README、CONTRACTS、STATUS、本 latest、verification/MUS-072.md/.json。
- 完成／数据：两首授权录音、74 窗，上传中断后复用原文件，真实 CLAP 恢复复用 4 批、补算 33 批，全复用 37 批时不再编码。复验停 worker 两次、终止 Java 一次，恢复 11.901、11.887、10.776 秒；每轮连续 5 次鉴权成功，撤权旧链接 404。热模型回环演练，不含巡检等待。独立 MySQL 8.0.46，CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus072-r1/r2，同内容不同 manifest。完整摘要、模型和命令见 docs/verification/MUS-072.md 与 JSON。
- 接口：B 私有 --job、bind --stop-after-upload、discovery_release.py --activate/--serve/--rollback，内部断连追踪 499。无公共 API、库表、依赖、UI 变更。
- 验证：maven_local.py -DskipTests package 通过，DiscoveryHttpTest 13 项通过，0 跳过。Python 63 项通过。drill_discovery_build.py、drill_discovery_release.py 通过。首次慢请求 BrokenPipeError 已修并复验，慢和满位均 503，坏证明被拒。
- 未执行／下一步：未跑 Java 全套、Vue、浏览器、多机压测、云部署、训练或人评。仅本机热模型、同绑定同 JAR，跨主机和大库待验证。下一阶段 MUS-073 Linux 启动、自动测试和 CI；仍需授权扩库和独立长测。
- 发布／占用：CLI push 缺凭据，使用已连接 GitHub 分别核对任务分支与 B feed。自启服务已停，双引用回读后释放实施文件，B 保留唯一台账。未推 main，未合并。
