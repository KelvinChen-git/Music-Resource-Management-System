# Account B — MUS-071 CP5：混合查询的端到端成本

- 任务／owner：MUS-071 CP5 review，阶段 in_progress。B 继续负责开发、集成、验证、发布及唯一 STATUS（MUS-067-B revision1），A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-071-encoding-cache，base 6594b367552546de256483ba514652a2867444c0。实现与建库 7244cf673e778b487d46081ab92f4f1b3741a20a，最终交付 SHA 见本次 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed 9eaf0d5b4e165a84e64a72cb389288c756a8e0f6。
- 修改：scripts/restore_discovery_b.py；bench/discovery 下 cache_probe.py、guarded_probe.py、search.js、verify_guarded.py；README、STATUS、本 latest、verification/MUS-071-CP5.md/.json/.csv。
- 接口：仅 B 私有运行子进程接收本轮 Java/MySQL PID。k6 只在显式选择时记录本地排名供对照，公开导出不含用户输入及响应。浏览器 API、数据库、依赖、生产 worker 和默认开关不变。
- 验证：maven_local.py -DskipTests package 成功，MySQL 8.0.46 重新上传审核两首授权开发录音，绑定 ID 1/2。CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus071-real-01，74 窗，manifest ab8ac0f95ab7ced79608f9ee9a09080f18fd1b553fa22919f78cb89aa610b949。41 项 Python、Node 语法和稳定序列化、restore_discovery_b.py run guard-01、verify_guarded.py 通过。Node 首次旧参数不支持已去掉，Git CLI 推送 128 后走 GitHub 连接。完整命令、分组、CPU 及失败见 docs/verification/MUS-071-CP5.md。
- 两首开发录音、74 窗，90 对六语言串行 Java p95 570.920 → 413.318 ms，结果顺序及区间一致。同机 2 RPS 各 60 秒，固定与去填充加复核分别成功 91/121、119/121，busy 503 为 30、2，成功 p95 587、471 ms；Python CPU 时间 84.073、57.929 秒。仍未达 300 ms，保持默认关闭。
- 未执行／下一步：本轮未跑 Java 单测、Vue/浏览器、独立压力机、训练、云部署或人评。下一步针对长输入与忙拒绝比较有限等待，保留默认关闭。070 真实扩库和独立长测仍缺。
- 发布／占用：运行服务已停止。任务分支和 B feed 分别回读后释放 CP5 实施文件，B 保留唯一台账。不推 main、不合并。
