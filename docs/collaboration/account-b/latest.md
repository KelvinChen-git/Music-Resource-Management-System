# Account B — MUS-069：真实审核音乐的 Java、CLAP 与 Sonora 联调通过

- 任务／owner：MUS-069 / review，B（MUS-067-B revision1 持续生效）。独立网页云端 clone / slot B，B 负责开发、集成、验证、发布和唯一 STATUS，A 暂停；合并由用户决定。
- 分支／基线／交付：codex/MUS-069-real-discovery-e2e，base 659a46953a93c83e966d2e8e1e4e36dd48379046，实模构建与 worker 验证在干净的 593463d8ff0b97fa6ce026c985508cd0423ec7d3；后续补 HTTP、故障及浏览器脚本和记录，最终 SHA 由本次 handoff.json 的 source_sha 给出。
- ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e；A source 082dadc35213a696107d6f4f966735d854d860d3；前 B feed d60802c523de16d97454f3c1f11293c6692a2bab，未重新移交。
- 修改：scripts/ 下 maven_local.py、prepare_real_discovery_catalog.py、test_real_discovery_catalog.py、discovery_real_smoke.py、discovery_real_faults.py、discovery_real_browser.cjs；AGENTS.md、README.md、docs/ 下 PROJECT、CONTRACTS、STATUS、verification/MUS-069.md、MUS-069.json、MUS-069-acceptance.csv 和本 latest。E41/E42、Java/Vue 产品行为、Sonora、数据库结构和锁不变。
- 完成：隔离空 MySQL V001/V002，真实账号登录和上传、元数据、管理员审核、唯一 musicid 及内容核对、重建索引、两种搜索、真实片段试听。上传后中断、恢复与重放仍为 2 上传 / 2 已审核。管理员在实模返回前撤审，Java 复核剔除一首；恢复后两首均可查，续播撤权拒绝。
- 验证：maven_local.py clean test package 345；node --test 89 与 npm run build；Python 回归 64 + 绑定 5，pip check 通过。build_discovery_index.py 墙钟 75.235s；verify_discovery_runtime.py 33.655s / 63 断言；probe_e41 两模式 Range 206；discovery_real_smoke.py 28 项、discovery_real_faults.py 5 项、Chromium 16 项通过。命令、环境、样本和失败追踪见本次源码 docs/verification/MUS-069.md，聚合及 SHA256 见同名 JSON，私有原件未提交。
- 数据／模型／索引：Morning、Take the Lead，Kevin MacLeod / CC BY 4.0，真实 development，ID 1、2，共 74 片段。CLAP A CPU FP32，checkpoint fae3e9c087f2909c28a09dc31c8dfcdacbc42ba44c70e972b58c1bd1caf6dedd，clap-A-fae3e9c0-identity-fulltext256-v1，mus069-real-01，manifest e0ff37ada18f6ecea72d0909055fe3fecf34a35e0552281498c607f49a57a60f。
- 未完成／限制：已解决临时 CA、UNIX socket、测试 BIT 比较和系统浏览器失效；保留失败证据。既有构建及列表分页警告待评估。两首实跑只证明集成；未做正式负载、扩库、人评、训练、参考音频输入或部署。MUS-070 / B 下一步固定清单与基准，合成检索与真实实模分报。
- 发布和占用：CLI push 因无交互凭据失败，按授权经 GitHub API 先任务分支后 B feed，非原子，以两个远端回读为准。核对后释放 069 实施文件，B 继续维护唯一台账。自启服务均已停止；不推 main、不自动合并。
