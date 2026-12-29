# MUS-075-A · 20 首真实录音的上传、检索和试听撤权

A 在独立分支 `codex/MUS-075-a-dev20-e2e` 上验证，基线 `56f6bb84ba3095e3fca41194e146480a307ee139`。用户明确授权 A 在独立分支继续开发，B 保留集成和唯一台账职责。B 的固定交接仍指向 `3013dd7f48b1b678b5a4823fc1d722eec69762fc`。本轮不改主程序、公共接口、界面、数据库迁移、模型或默认配置。

## 证据范围

- [隔离环境](../../scripts/dev20_stack.py)每次在 A 的新目录启动独立 MySQL 实例，以 V001 和 V002 建空库，生成三名临时用户。只有测试身份直接写入 SQL。录音上传、元数据录入、批准、拒绝和重新批准均走 Java API。逐首检查待审记录与上传归属、文件大小、MD5 和实际文件 SHA-256，再以本次审核获得的 ID 重写来源证明。没有复用历史授权。
- 复用 [MUS-074-A](MUS-074-A-dev20.md) 同一作者的 20 首授权开发录音。真实 CLAP A 采用 CPU FP32、全文本和原有 identity 版本。索引 `mus075-a-dev20-v1` 包含 624 个窗口。模型、音频、日志、账号、索引和数据库都留在本机忽略目录。
- [整链路测试](../../scripts/verify_dev20_stack.py)使用固定英文描述，经 Java 向私有 Python HTTP 服务分别发起片段、整曲搜索。两种模式各返回 20 首，逐项检查去重、内容身份、标题、作者、分数顺序、片段索引归属及时间边界。20 次媒体范围请求均返回 206，首 32 字节与对应文件相同。匿名搜索和匿名媒体请求均返回 401，错误内容摘要返回 409。
- 普通用户拿到结果后，管理员拒绝片段模式首位曲目，索引保持不变。两模式均只剩 19 首，相对顺序不变，原媒体链接返回 404。重新批准后，原链接返回 206，片段搜索恢复完整顺序。
- [Chrome 实测](../../scripts/dev20_browser.cjs)使用 Vue 生产构建及 Vite 本机预览代理。普通用户登录后，两种模式展示的前十名与 Java 前十名一致。点击非零起点的片段后只有一个播放器播放，底栏显示正确曲名。点击进度条中点，音频时间进入片段中点 ±600 毫秒。暂停期间再次经管理员 API 拒绝，续播重新取媒体得到 404，出现错误提示并释放音频。再次搜索展示原第 2–11 名，重新批准后恢复首屏和播放。退出登录后无旧结果、播放器或本地令牌。浏览器未使用接口模拟。
- 本次只验证本地开发环境。没有把这批曲目加入日常使用的数据库，也没有在 B 的 Linux 部署上操作。未跑生产压测、模型训练或人评。固定查询、单一作者和 20 首样本不足以证明语义质量、规模或延迟目标。进度条测试覆盖检索片段，不涉及审阅页整曲拖动。

## 运行记录

初次上传验证和建库以 `48f5626` 为基线，开发中工作区有未提交测试代码。run-01 的搜索、范围请求和权限验证通过，启动浏览器子进程时 Python 将字符串传给二进制管道，触发 `TypeError: memoryview: a bytes-like object is required, not 'str'`。改为 UTF-8 字节后 run-02 通过。补上首屏补位、恢复排序和进程退出检查后，以干净提交 `2ad1a4cbff30e09a0ba651ac45350a48d7ac0f08` 在新数据库执行 run-03，所有步骤通过。临时 Java、MySQL、worker 和预览服务退出后均检查了端口。

run-03 建库用时 14.646 秒，复用 166 批，新增编码 0 批。独立重算使用 run-03 已核准的录音和全新任务目录。共编码 166 批，复用 0 批，用时 61.047 秒。两次的 features.npz、manifest.json 和 build-proof.json 用 cmp 核对，均逐字节一致。以新 ID 执行 [MUS-035 历史回放](../../scripts/verify_discovery_dev20.py)，8 条描述的 16 份完整排序、320 个首选片段全部一致，最大分数绝对误差小于 1.18e-7。

| run-03 文件 | SHA-256 |
|---|---|
| bound/catalog.json | `6cc516369b2e57fa5ea170297e0b14a81d708886442d0c50a679b731159272eb` |
| index/manifest.json | `898e1203bf4d4a3cf5b7ab272c783ad05d9572850b2747f6881ceb5e951ca182` |
| index/features.npz | `6fd0edadc8c460fa8de28ab66374e9a994b5e96ff1e736006977b89def764613` |
| result.json | `7296b4e3e26cc8f140697e3b72d046e6653055fbede4337e5c3cb99b53acbe49` |

## 复验

本次在 macOS arm64、JDK 17、MySQL 8.0.41、Node 22.23.3、Python 3.12.10、Playwright Core 1.56.1 和 Chrome 159 上运行。已有项目依赖和 FFmpeg，使用 [MUS-074-A 复验条件](MUS-074-A-dev20.md#复验条件) 中的 Python 环境、MUS-032/033 输入与固定权重缓存。MySQL 的 bin 目录、Node、Java、FFmpeg 均在 PATH，Maven 本地仓库需有 jbcrypt 0.4。脚本要求从本仓库运行，专用目录为 `.local/a/mus075`，输出名以 run- 开头且不得已存在。首次运行会产生私有数据副本和检查点，复跑须保留私有目录权限。

```bash
set -e
umask 077
D="$PWD/.local/a/mus075"
mkdir -p "$D"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_CACHE="$PWD/.local/a/mus074/dev20/cache"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
npm install --prefix "$D/tools" --no-audit --no-fund --ignore-scripts --no-save playwright-core@1.56.1
(cd music && sh ./mvnw -B -ntp -DskipTests package)
(cd web && npm run build -- --outDir "$D/dist")
python scripts/verify_dev20_stack.py --output "$D/run-04"
```

如需独立重算，在同一干净提交上使用另一组未占用目录。以下示例接续上面的 run-04。

```bash
model=(--checkpoint .local/a/mus074/dev20/weights/music_audioset_epoch_15_esc_90.14.pt --offline-cache .local/a/mus074/dev20/cache)
python scripts/build_discovery_index.py --slot a --audio-root "$D/run-04/bound" --catalog "$D/run-04/bound/catalog.json" "${model[@]}" --index-version mus075-a-dev20-v1 --batch-size 4 --job "$D/recheck-job" --output "$D/recheck-index"
for file in features.npz manifest.json build-proof.json
do
  cmp "$D/recheck-index/$file" "$D/run-04/index/$file"
done
python scripts/verify_discovery_dev20.py --index "$D/recheck-index/manifest.json" "${model[@]}"
```

以下为本机回归。Java 默认与显式选择各 345 项通过，两次选择相同，不重复计数。前端 89 项，Python 100 项，均无失败或跳过。含 [7 项新增测试](../../scripts/test_discovery_dev20_stack.py)，覆盖已有端口、环境隔离、输出范围、结果身份、排序和片段检查。构建有前端包大小告警。此分支不在现有 GitHub Actions 的 push 触发列表内，未将其他分支托管结果计入。

```bash
(cd music && sh ./mvnw -B -ntp test)
python scripts/ci_checks.py java
(cd music && sh ./mvnw -B -ntp -Dtest='*Test' test)
python scripts/ci_checks.py java
python scripts/ci_checks.py web
TMPDIR="$PWD/.local/a/mus075" python scripts/ci_checks.py python
```
