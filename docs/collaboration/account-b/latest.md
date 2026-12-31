# Account B — MUS-080 双相位定位与 081/082 复核

- 任务／owner：MUS-080 review，B 继续负责开发、集成、发布和唯一台账，A 提供独立增量，用户决定最终合并。
- 分支／基础 SHA／交付 SHA：codex/MUS-080-b-dual-phase，直接基线 A 90e679c20a515bd7c107ca8ebd273e999b754dcb，继承 B 05837a1c7a2ef87a57904165460a2c006c1f2b00，冻结实现 5bb9418244d6698177e4615bd50d6a9e7aba0d28，最终交付见 handoff.json 的 source_sha。ack_peer_feed_sha: 98011ed350232c803605413e8075b4c0438cbba3，前 B feed 5ee7fbbcf6b8ad678b1fd3306c1d58f4599b2b89。
- 给 A：已收到并在 B 分支接入 081/082 离线工具。report_dev20_alignment.py / report_dev_noise.py 复算前五 187/200、波形组合 127/160，未在 B 重跑 A 的 20/40 首语料。082 有 20/160 次原曲未进前五；优先区分候选漏召回、同源定位和近似录音歧义。B 计划负责 083 的查询成本对照。
- 修改：services/audio-search/discovery_alignment.py、scripts/test_discovery_dual.py、scripts/verify_discovery_dual.py、scripts/report_discovery_dual.py、README、STATUS、B latest、docs/verification/MUS-080-plan.json、MUS-080.md 和 MUS-080.json。
- 实现／接口：查询端再偏移 5 ms，两相位统一峰值和歧义判断，参考数组不加倍；低置信度退回 CLAP。无在线 API、权限、片段 ID、模型、依赖锁、库表或 UI 变更。
- 验证／版本：ci_checks.py python 146 项通过，verify_discovery_dual.py 真实离线执行，report_discovery_dual.py 复算通过。clap-A-fae3e9c0-identity-fulltext256-v1，mus068-clap-a-identity-v1。真实 2 首 / 74 窗，079 全部 48 条复现；118 条联合命中单相位 100、双相位 104，各 118 次排除无误认。48.995 秒 MP3 命中精确起点；额外 p95 52.390→102.533 ms。加噪子组双相位 7/18，追加单曲波形复核 16/18。[报告与复现命令](../../verification/MUS-080.md) / [逐条数据](../../verification/MUS-080.json)。
- 未完成／未执行：140.999 秒 MP3 仍偏 110.999 秒，0 dB 两次错曲。未验证大库泛化、现实噪声、近似版本、人评、托管 CI、云部署或线上性能；未重跑 Java、Vue、MySQL。
- 下一步：**MUS-083 / B / planned**：先确认 A 新交接与占用，再做按需第二相位与首次扫描复用对照，复测 080 全部样本、新起点、重复片段和异曲拒识，报告命中、回退、p50/p95 与内存。保留跨相位歧义检查；评估前五漏召回与受控在线接入成本，暂不改公共契约。
- 推送／释放：授权 GitHub 连接分步发布任务分支与 B feed，非原子，回读后释放本轮文件，B 保留台账。没有常驻服务，未推 main 或合并。
