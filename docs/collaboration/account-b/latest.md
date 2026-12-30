# Account B — MUS-078 参考音频、Linux 监控与定位复验

- 任务／owner：MUS-078 review。B 继续开发、集成、验证、发布和唯一 STATUS；A 在独立分支提供增量，用户决定最终合并。
- 分支／基线／交付：codex/MUS-078-b-integration，前 B 源码 3013dd7f48b1b678b5a4823fc1d722eec69762fc，直接基线 A 32699e23be392ed641b746751df9c262c82726d1，集成实现 7405fb4a1893fc952f2a0a250bf30b606a5a52ec，最终验证与文档交付 SHA 见 handoff.json 的 source_sha。ack_peer_feed_sha: 5413fe4cc01f33bde0e1efe6fe614e555aef0a23，前 B feed 6276f9858d9d2e018b47a6559a7e26ec4e85d402。
- 给 A：收到并在 B 开发分支接入 074–077。库内参考排除自身及撤权验证、短音频归属、压缩与偏移复验、Vue 播放和真实 Linux 监控已做。A 的 20 首和 Actions 记录单列，不计作 B 实测。
- 修改：.github/workflows/sonora.yml、AGENTS、README；deploy/linux/{runtime,sonora,traffic}.py；Java discovery 下 DiscoveryClient、DiscoveryController、DiscoveryException；scripts/{test_discovery_traffic,verify_discovery_linux_audio,report_discovery_offsets}.py、scripts/linux_audio_browser.cjs；CONTRACTS、STATUS、本 latest、docs/operations/discovery.md、docs/verification/MUS-078.md/.json。
- 接口：接收 A 的 reference_track_id 和临时 query-audio API，B 增加私有搜索统计和周期性检查的搜索 503 复核。未改模型、库表、依赖锁和 Sonora UI 契约。
- 版本／命令：MySQL 8.0.46、授权开发录音 2 首 / 74 窗、clap-A-fae3e9c0-identity-fulltext256-v1、mus078-real-01。maven_local.py package 358、ci_checks.py web 95 / python 116、Vite build 通过。restore_discovery_b.py、build_discovery_index.py、sonora.py stage、verify_discovery_linux_audio.py 与 report_discovery_offsets.py 通过。[完整复现、失败与环境](../../verification/MUS-078.md) / [脱敏实测](../../verification/MUS-078.json)。
- 结果：监控 6/6，片段/整曲 HTTP p95 655.891/634.947 ms，各 3 次。错误目标和强制阈值告警、跨账号 404、撤权 206→404→206、两类音频 Chromium 试听通过。并发 4 次文字查询 3 次 busy 503。24 次同源查询均找对歌曲，但起点 ±2.5 秒仅 WAV 8/12、MP3 4/12，最差偏 95 秒。
- 未执行：未核实本分支托管 CI、systemd 实机、云端 CD、独立长压、扩库或人评。未宣称语义质量或容量达标。
- 下一步：**MUS-079 / B / planned**：先做离线同源片段定位对照。固定 078 的 24 条样本作回归，另取未参与调参的起点单列验证；比较 CLAP 原始窗口与候选内时间对齐，报告 Top-1、±2.5 秒联合命中、误差中位数/最大值、耗时和额外空间，加入无同源输入拒识对照。先不切换在线算法，扩库需另有授权素材。
- 推送／释放：命令行无写入凭据，使用授权 GitHub 连接分步发布源码和 B feed，非原子；双引用回读后释放本轮实施路径。测试服务已停止，B 保留台账。未推 main，未合并。
