# Account B — MUS-071 CP1：CLAP 重复输入编码对照

- 任务／owner：MUS-071 CP1 review，阶段 in_progress；B 持续负责开发、集成、验证、发布和唯一 STATUS（MUS-067-B revision1）。A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-071-encoding-cache，base d5c039f1a4c1fea49b203a82cf7d6e5d9504cbb4。实测服务及构建 9d0159ac21f35c5b1f3243cb517879dd1df604e7，对照工具 050921bdf5a1fe08097125484ceedfd35adf77ff。最终交付 SHA 取本次 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e；前 B feed c294abd0d3347dafce210c878c0fc460bbbb50ba。
- 修改：services/audio-search 的 discovery_build、discovery_server、discovery_cache；scripts 的 restore_discovery_b.py 和 test_discovery_cache.py；bench/discovery 的 cache_probe.py、cache_report.py、probe.py、stages.py、search.js；README、CONTRACTS、STATUS、verification/MUS-071.md/.json/.csv、本 latest。
- 接口：内部 worker 可选 --text-cache-size 0..1024，默认 0。每实例随机密钥 HMAC、LRU、300s 绝对有效期，只复用校验后的文本向量。鉴权、候选过滤、准入、排序和媒体复核照常执行；浏览器 API、数据库、依赖和 UI 无变更。
- 验证：maven_local.py clean test package 345；Python 检索/构建/绑定/缓存/统计 15+23+5+6+4；真实接口 28 通过。独立 MySQL 重做上传审核绑定，CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus071-real-01：2 首开发曲 / 74 窗，manifest a6a7c9bef8f95a23fd8eab76e794dc464c33837a625e31b363799098b1954d4e。8 次未命中及 16 次命中结果与禁用完全一致；撤权后旧地址 404，复审恢复 Range 206。
- restore_discovery_b.py run + cache_probe.py：同机 1 RPS、片段模式、8 条循环描述、每组 3×20s，关闭成功 53/63（10 次 busy），完全预热 62/62，各轮成功请求 p95 中位数分别 1463 / 111 ms。未命中编码中位数仍为 831 ms，不代表常规查询达标。首次驱动模块重名，修正后重跑。CLI push 128 后环境重置，原始日志未保留；用此前核验输出重建公开汇总，重测缓存 6、统计 4，cache_report.py 复算通过。完整命令、失败和证据边界见 docs/verification/MUS-071.md。
- 未执行／下一步：未重新跑浏览器、查询中注入、训练、人评或云部署。保持默认关闭。冻结 200 条负载描述，核验未见及混合查询与准入；070 授权扩库和独立压力机长测仍未完成。
- 发布／占用：自启服务已停止。GitHub API 先任务分支再 B feed，非原子发布，分别回读后释放 CP1 实施文件，B 保留唯一台账。不推 main 或合并。
