# Account B — MUS-070 CP1：运行基准，实模 1 RPS 出现拒绝

- 任务／owner：MUS-070 / CP1 review，阶段 in_progress；B，独立 slot B，MUS-067-B revision1 持续，A 暂停，B 保留开发、验证、发布和唯一 STATUS。用户决定合并。
- 分支／基础 SHA／交付 SHA：codex/MUS-070-discovery-baseline，被测源码与 base d176967e5f9169ad7fc6e41e83b29937e3654ec0，交付见本次 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e；前 B feed 45c19915ee478e6932d0ed5fc8dbb39fad8833de，该 feed 已回读并确认 069 交付。
- 069 已通过：真实上传、审核、数据库 ID、实模索引、Java 两模式与 Sonora 试听/撤权。详见源码 docs/verification/MUS-069.md。未变更 E41/E42、生产实现、模型、依赖锁、权限或 schema。
- 070 改动：bench/discovery 下 search.js、queries.example.json、probe.py、test_probe.py、synthetic.py；docs/verification 下 MUS-070.md、MUS-070.json、MUS-070-probe.csv、MUS-070-synthetic.csv；README、STATUS 及本 latest。运行命令、阶段计时、环境、失败、摘要与复现限制见 MUS-070.md/JSON。
- 验证：test_probe.py 3 项通过；k6 0.57.0 运行 search.js，probe.report 核对两次真实窗口。8 条循环描述，mus069-real-01 / clap-A-fae3e9c0-identity-fulltext256-v1，真实 2 首 74 窗口。每模式 1 RPS × 60s，片段 43/60、整曲 46/61 成功，p95 1593/1627 ms，合计 32 次 503、无超时或丢迭代。未达到目标，未升档，未核实每次服务端原因。公开封装未另跑一轮。
- synthetic.py 独立 Linux 单 BLAS 线程、seed 70069、synthetic-vector-v1；1k/10k/70k 窗口、两分布、三可见度、四个 K、双模式。144 组 2160 次观测，结果与同实现冻结前缀一致。不是 2000 首真实音乐，不报告质量或端到端提速。
- 未完成／下一步：CP2 补分阶段与许可观测、降档探测；扩库需更多已授权原件，正式基线需独立压力机和 3 × 10 分钟对照。未训练、未人评、未部署或创建付费资源。
- 发布／占用：CLI 无写凭据，按授权使用 GitHub API 先 source 后 B feed（非原子，分别核对）。自启服务已停，CP1 文件发布核对后释放，B 保留唯一台账，未推 main 或合并。
