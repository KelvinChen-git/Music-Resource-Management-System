# Account B — MUS-073 Linux 部署与 CI

- 任务／owner：MUS-073 review。B 开发、验证、集成、发布及唯一 STATUS，MUS-067-B revision1 持续有效，A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-073-linux-ci，base a90447bcec6813a36131ab3819c08c8d81d569f5。构建 592e32aa12169994471402ddd14b01576f813321，工作流 cb8b6ba8811c4caa986fdfce04e507cad044a0fe，Linux fc14aecf077c67ef5b34e5cda976e728118700f1，修复 d623921509288d511924cdc741f4060e8ebdf4c0。交付 SHA 见 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed a04bb464d7697223d89fb87fd70635ed054637e3。
- 修改：.github/workflows/sonora.yml；deploy/linux 下 nginx.conf.in、runtime.py、runtime.env.example、sonora.py、sonora.service；scripts 下 ci_checks.py、ci_discovery.py、discovery_browser.cjs、test_discovery_linux.py、verify_linux_restart.py；README、CONTRACTS、STATUS、本 latest、docs/operations/discovery.md 和 docs/verification/MUS-073.md/.json。
- 实现与验证：Java 345、Node 89、Python 74 项通过，合成空库 43 项 API、14 项浏览器检查通过。真实 CLAP 单机启动 31.10 秒、R2 切换 31.82 秒、强停 worker 后恢复 R1 并连过 5 次鉴权查询 32.22 秒，指针重启 30.97 秒。maven_local.py package 含显式 agent，npm ci 和 build，ci_checks.py、ci_discovery.py、sonora.py drill、verify_linux_restart.py 均在 Linux 通过。systemd 模板仅静态验证。缺浏览器、Mockito attach、stage 及探针失败与复验见报告。
- 接口／版本：仅私有运维 CLI 和 Nginx 回环静态入口，不改公共 API、模型、依赖锁、库表或 UI。合成三段纯音与真实两首授权开发录音分开。MySQL 8.0.46，74 窗，clap-A-fae3e9c0-identity-fulltext256-v1，mus072-r1/r2，详见 JSON。
- 未执行／下一步：GitHub 托管运行无可核验记录，未实机运行 systemd、云部署、CD、大库压测或人评。MUS-074 监控与部署检查，无费用授权只在本地验证。授权扩库、参考音频检索待办。
- 推送／释放：命令行缺写入凭据，使用授权 GitHub 连接分步发布源码与 B feed，非原子，双引用回读后释放实施文件。自启服务停止，保留 B 台账；未推 main、未合并。
