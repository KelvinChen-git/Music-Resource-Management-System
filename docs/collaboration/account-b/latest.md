# Account B — MUS-079 离线同源起点校正

- 任务／owner：MUS-079 review，B 负责开发、集成、发布与唯一台账，A 独立增量。用户保留最终合并决定。
- 分支／基础 SHA／交付 SHA：codex/MUS-079-b-alignment，base 91d8f913c666345c93e0ee886eccbe350858b32c，算法和冻结方案 c73ac69f4ac7a89dcfdf8ed6139ccf40f705c084；交付见 handoff.json 的 source_sha。ack_peer_feed_sha: 5413fe4cc01f33bde0e1efe6fe614e555aef0a23，前 B feed 47ce9b028e2c23bd93c6f14f226a37f0fd292cee。
- 修改：services/audio-search/discovery_alignment.py、scripts/verify_discovery_alignment.py、scripts/report_discovery_alignment.py、scripts/test_discovery_alignment.py、README、STATUS、本 latest、docs/verification/MUS-079-plan.json、MUS-079.md 和 MUS-079.json。
- 实现与接口：仅对第一首允许候选做离线频谱差分对齐，歧义或低分回退到 CLAP，未改在线 API、片段 ID、权限、模型、库表或依赖锁。
- 验证／版本：prepare_discovery_assets.py --verify-only 通过；ci_checks.py python 122 项通过；verify_discovery_alignment.py 实模运行、report_discovery_alignment.py 复算通过。clap-A-fae3e9c0-identity-fulltext256-v1，mus068-clap-a-identity-v1，与 078 特征摘要一致，沿用离线 ID。真实 CLAP，2 首开发录音 / 74 窗。078 基线 24/24 复现。原曲第一且起点误差 ≤2.5 秒：回归 12→24/24，新起点 13→23/24；移除原曲后 0/48 接受同源定位。额外 p95 59.354 ms，参考数组 906,744 字节。48.995 秒 MP3 回退仍偏 31.005 秒。[命令、证据与失败记录](../../verification/MUS-079.md) / [JSON](../../verification/MUS-079.json)。
- 未执行：未重跑 Java、Vue、MySQL、托管 CI、在线压测或云部署；未训练、未扩库或做人评。新起点不是新歌曲。078 并发繁忙仍待解决。
- 下一步：**MUS-080 / B / planned**：保持 079 参数与分组作为回归，先冻结新起点，再比较单相位与双相位（补 5 ms）对齐。检验 48.995 秒失败及其他偏移、重复片段和异曲拒识；同时报告 p95、空间与回退。通过前不修改在线片段 ID、鉴权和试听契约。
- 推送／释放：授权 GitHub 连接分步发布任务分支与 B feed，非原子，回读后释放本轮实施文件，B 保留台账。无服务常驻，未推 main 或合并。
