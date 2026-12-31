# Account B — MUS-083 按需第二相位扫描

- 任务／owner：MUS-083 review。B 继续开发、集成、发布和维护唯一台账，A 可独立增量，用户决定最终合并。
- 分支／基础 SHA／交付 SHA：codex/MUS-083-b-adaptive-alignment，base 1bc2e519bdbc98333108e830eeb8bc60b6835c56，实现与方案 5b7e282839dc2a3aba4b04578a643d9b079774ef，最终交付见 handoff.json 的 source_sha。ack_peer_feed_sha: 98011ed350232c803605413e8075b4c0438cbba3，前 B feed a6131f87888eb7e7bb4c5f4c9ab65d41ed3d2fa1。
- 修改：services/audio-search/discovery_adaptive.py、scripts/test_discovery_adaptive.py、scripts/verify_discovery_adaptive.py、scripts/report_discovery_adaptive.py、README、STATUS、B latest、docs/verification/MUS-083-plan.json、MUS-083.md 和 MUS-083.json。
- 实现／接口：第一相位 FFT 相关，复用相邻得分约束第二相位精算范围，保留跨相位歧义、密集和长输入回退。离线实验，公共 API、权限、模型、索引格式、库表、依赖锁和 UI 不变。
- 验证／版本：ci_checks.py python 154 项通过；verify_discovery_adaptive.py 实模运行、report_discovery_adaptive.py 脱敏复算通过。clap-A-fae3e9c0-identity-fulltext256-v1，mus068-clap-a-identity-v1。B 真实 CLAP 2 首 / 74 窗，080 的 118 条与新增 40 条、另 158 条移除原曲对照，316 次定位或拒绝逐条一致。联合命中均 142/158，误认均 0/158。单曲定位 p50 94.552→44.598 ms，p95 148.054→77.443 ms（−47.7%），不含 CLAP 和网络。[完整复现和失败](../../verification/MUS-083.md) / [JSON](../../verification/MUS-083.json)。
- 未完成／未执行：143.015 秒两例均拒绝校正，MP3 回退偏 28.015 秒。复核 082-A 的 20 次前五外漏召回中 15 次为 0 dB；未在 B 重跑 A 大库。未测 Java、Vue、数据库、托管 CI、云部署、人评或在线容量。
- 下一步：**MUS-084 / B / planned**：先核对最新 A 交接与占用，优先验证多候选搜索与短期查询签名的生命周期。复用每次查询的双相位签名、在白名单内对照逐曲与批量，验证跨账号、过期、撤权、版本切换、重复片段与延迟/空间上限；先内部验证，不默认开启，不改公共试听契约。
- 推送／释放：使用授权 GitHub 连接分步发布源码与 B feed，非原子；双引用回读后释放实施文件，B 保留台账。未推 main 或合并，无常驻服务。
