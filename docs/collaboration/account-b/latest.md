# Account B — MUS-071 CP4：多语言与近分排序保护

- 任务／owner：MUS-071 CP4 review，阶段 in_progress。B 负责开发、验证、集成、发布及唯一 STATUS（MUS-067-B revision1）。A 暂停，用户决定最终合并。
- 分支／基线／交付：codex/MUS-071-encoding-cache，base a3022fd59487aa8c398da2dd71ae6b73795a8530。实现 c6e62803d2ac8dad53739cd94df97944b7af9d26，实验 66b4299788236ee80dfb362ac7911d72af507da7，修正及实跑 4d3a14f91e2cecfc9232056112415608eab87d44。最终交付 SHA 为 handoff.json 的 source_sha。ack_peer_feed_sha：45b366229170f3af00456ba96fbada5946e5f61e，前 B feed cc4524ec8e4207961dad474f0785a88148aa8d24。
- 修改：services/audio-search/discovery_index.py 和 discovery_cache.py、scripts/test_discovery.py、bench/discovery 下 multilingual.json、stability_probe.py、verify_stability.py；README、CONTRACTS、STATUS、本 latest、verification/MUS-071-CP4.md/.json/.csv。
- 接口：可选去填充模式检查歌曲和片段近分，≤2e-5 时用固定长度在相同候选上重新编码排序一次；异常不返回未经复核结果，缓存命中仍检查。内部 trace 增加 fixed_recheck；默认关闭去填充，不改浏览器 API、数据库、模型、索引格式或权限。
- 验证：scripts/test_discovery.py 21、test_discovery_cache.py 6、test_discovery_build.py 25、bench/discovery/test_padding.py 2 通过；stability_probe.py --output .local/b/cp4-02、verify_stability.py 通过。沿用 068 开发 ID，CLAP A CPU FP32 clap-A-fae3e9c0-identity-fulltext256-v1，mus068-clap-a-identity-v1，真实 2 首 74 窗。初版测试误改只读数组、cp4-01 英文超限样本过长已修复。命令、失败、版本、边界见 docs/verification/MUS-071-CP4.md。
- 真实 CLAP 六种语言 90 对，纯编码 p95 566.228 → 439.899 ms，长输入去填充后仍为 458.199 ms。12 次超限全部拒绝。真实两曲、合成 70k 窗及刻意构造的近分组，双模式保护后共 540 次对照无排序或时间差异；仅构造组无保护时各有 83/90 换序。默认关闭去填充；未测复核后的端到端延迟或语义质量。
- 未执行／下一步：未重跑 Java、MySQL、浏览器、HTTP 压测、人评、训练或云部署。继续长短混合流量复核成本、070 授权扩库及独立长测。
- 发布／占用：任务分支与 B feed 分别回读核验后释放 CP4 实施文件，B 保留唯一台账。未推 main，未合并。
