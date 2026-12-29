# MUS-074-A · 目标发布检查与托管联调

基于 B 的 `codex/MUS-073-linux-ci` 提交 `3013dd7f48b1b678b5a4823fc1d722eec69762fc`。B 交接分支提交 `6276f9858d9d2e018b47a6559a7e26ec4e85d402` 的报告与源码副本 SHA-256 一致。A 的增量分支为 `codex/MUS-074-a-monitoring`。B 负责集成和唯一台账。

## 发布验收

[检查命令与告警定位](../operations/discovery.md#发布后检查与告警) · [实现](../../deploy/linux/monitor.py) · [回归测试](../../scripts/test_discovery_monitor.py)

服务自动回退时，普通就绪检查可能在旧版本上成功。新增命令先核对预期发布名、发布记录和当前指针，再复用制品及就绪检查。读完整个检查周期后，再核对指针对应的文件身份和修改时间。即使切回相同内容，期间发生的原子替换也会导致失败。监控只查询，不触发切换或重启。

每轮按片段、整曲顺序发出两次鉴权查询。检索耗时从发送请求前计到收到响应体，排除登录、媒体校验。结果版本、片段和媒体权限检查全部通过才计为有效样本。报告只含运行时间、版本、计数、分位数、失败阶段及查询响应码等运维字段。退出码和 JSON 可供本机收集器调用。

## 本机复验

在 macOS、Python 3.12、NumPy 1.26.4、soundfile 0.13.1、librosa 0.11.0、soxr 1.1.0 和 FFmpeg 7.1 环境执行。以下命令使用项目现有忽略目录保存临时测试文件，要求 FFmpeg 在 PATH 中。

```bash
mkdir -p .local/a/mus074
TMPDIR="$PWD/.local/a/mus074" python3 scripts/ci_checks.py python
python3 scripts/test_discovery_monitor.py -v
python3 scripts/test_discovery_ci.py -v
git diff --check 3013dd7f HEAD
```

- 85 项 Python 校验通过，0 失败、0 跳过，含 9 项监控测试、2 项 CI 清理测试。测试使用临时发布包、模拟索引和回环 HTTP 测试服务，复验双模式三轮、回退、损坏制品、指针替换、重复键、版本不符、媒体撤权、部分 503、超时、阈值和输出脱敏。
- 本机无 B 的 Linux 发布指针，直接调用 `monitor.py r1` 返回退出码 1、pointer 告警和零有效样本。轮数为零和非有限阈值各返回 2。真实部署成功路径仍需在有已发布制品的私有 Linux 主机复验。未测真实流量吞吐、模型质量、自动通知或系统服务托管。
- 首次全套测试在 macOS 的 /var 临时目录别名触发现有路径校验，改用实际目录后原 74 项全过。早期模拟 HTTP 方法缺省参数与实际调用不一致，修正后新增测试全过。未放宽路径检查。

## GitHub Actions

| 代码 | 回执与结果 |
|---|---|
| `3013dd7` | [B 的最后一次运行](https://github.com/KelvinChen-git/Music-Resource-Management-System/actions/runs/52422742622) 中 verify 成功，synthetic 在原生 mysqld 初始化时退出 1。私有数据库日志未公开，无法进一步确认主机失败原因。 |
| `fb83316` | [Compose 首次复验](https://github.com/KelvinChen-git/Music-Resource-Management-System/actions/runs/52424819252) 中 Java 345、Node 89、Python 83 项通过。空库、迁移和 API 流程完成，浏览器子进程退出 1，容器、网络、卷清理完成。 |
| `85c35dd` | [托管复验通过](https://github.com/KelvinChen-git/Music-Resource-Management-System/actions/runs/52425236900)。verify 1 分 29 秒，Java 345、Node 89、Python 85 项均为零失败、零跳过，应用构建完成。synthetic 2 分 28 秒，其中脚本 48.046 秒，43 项 API 和 14 项浏览器检查通过。日志确认容器、卷和网络已清理。 |

托管 synthetic 在一次性 Ubuntu 运行器里使用 Playwright Core 1.55.0 和与 B 的 Linux 验证一致的 Chromium 140.0.0 包。浏览器失败时仅公开检查数量、退出码和脚本行号。上一次失败的原始浏览器日志留在已销毁的运行器，无法确定具体原因。正式使用的系统服务、原生 MySQL 和模型资产不参加该作业。工作流仍有旧版 GitHub Actions 运行时与 setup-java v4 弃用提示。

后续在持有真实部署的私有 Linux 环境中，分别对预期发布与回退版本运行检查，核对实际版本、两种模式的有效样本及告警退出码。用实际请求日志另行统计吞吐与繁忙拒绝，避免从固定探针推断用户流量。
