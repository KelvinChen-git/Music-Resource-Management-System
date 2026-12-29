# Sonora Linux · 单机 B 验证槽

目标是隔离 Linux x86_64 主机的私有验证部署。以下命令从仓库根目录以普通用户执行。只使用已验证有权使用的本地录音及离线模型；不要上传 .local、测试账号、原始日志、截图或数据库。仓库工作流没有真实部署权限。不要在已有数据的机器上运行 CI 夹具。

## 空槽 CI

[工作流](../../.github/workflows/sonora.yml) 在 PR、指定分支 push 和手动触发时分别运行 verify、synthetic。工作区各自独立，contents 只读，checkout 不保留凭据。checks 非零会使 job 失败；是否强制合并前通过取决于仓库保护策略。没有设置云端密钥或发布任务。

依赖：Linux、完整 JDK17、Python3.12、Node 22.22.0、ffmpeg/ffprobe。以下需要普通用户可写的全新独立 checkout，配置好 JAVA_HOME，系统已有 Nginx、MySQL 8 Server/Core 和 Client、Chrome，或提供下面列出的绝对路径。主机只需开放自身回环端口。MySQL 数据目录在槽内初始化，由脚本管理进程，不能连接已有实例。

```bash
python3 scripts/dev.py setup --slot b
python3 scripts/maven_local.py --slot b --java-home "$JAVA_HOME" -- -B -ntp "-DargLine=-javaagent:$PWD/.local/b/maven/repository/net/bytebuddy/byte-buddy-agent/1.15.11/byte-buddy-agent-1.15.11.jar" package
python3 scripts/ci_checks.py java
npm ci --prefix web --no-audit --no-fund
python3 scripts/ci_checks.py web
npm --prefix web run build
```

上述 Maven 命令通过项目已解析的 Byte Buddy agent 避免 Mockito 动态 attach；依赖升级时同步核对版本。真实 CI 的 synthetic job 跳过 Maven 测试并重打包，verify 独立跑完整测试。Python 单测在独立虚拟环境内执行：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install numpy==1.26.4 soundfile==0.13.1 librosa==0.11.0 soxr==1.1.0
.venv/bin/python scripts/ci_checks.py python
```

在另一个一次性 checkout 先按前文执行 setup、Maven 和 Web 构建，再执行下列命令，Python 虚拟环境只需 numpy 1.26.4。必须先确认 Chrome **实际二进制**可执行。合成浏览器夹具默认使用无沙箱模式，限临时隔离环境和本地页面。

```bash
export BROWSER=/usr/bin/google-chrome
export NGINX=/usr/sbin/nginx MYSQL_PREFIX=/usr
export PW_MODULE="$PWD/.local/b/tools/node_modules/playwright-core"
npm install --prefix .local/b/tools --no-audit --no-fund playwright-core@1.55.0
.venv/bin/python scripts/ci_discovery.py
```

成功输出 synthetic_fixture、api_checks、browser_checks、elapsed_s。脚本只接受没有 mus071、mus068 的 B 槽；运行结束后保留私有失败日志和截图，重试用新 checkout。不要删除或覆盖现有槽。单测和浏览器不证明真实检索质量。

## 私有真实版本

只在受控主机使用，不能在 PR 或合成 CI 中运行。由本机用户持有独立 B 仓库、数据库、测试读者账号和授权材料。按 [MUS-072](../verification/MUS-072.md) 的新槽流程做完绑定和 drill_discovery_build；数据库为其专用 MySQL Community 8.0.46 布局，完整工具路径见 [CP5](../verification/MUS-071-CP5.md#复现)。使用同一台机器、同一 checkout、同一绑定；不对已有库初始化、不复制其他账号状态。至少一首审核通过且可见。此版只适合两首开发集的验收。准备与源码匹配的 Linux 构建目录 BUILD（见上节 Maven、web；不需要合成测试数据库），检查代码干净且来源可信。发布包记录所提供目录的 Git HEAD，不证明外部传入产物的构建来源；使用新目录执行构建并保留命令和摘要。

```bash
umask 077
export D="$PWD/.local/b/mus071" P="$PWD/.local/b/mus068/venv/bin/python"
export JAVA_HOME="$D/jdk" MYSQL_PREFIX="$D/mysql/usr" NGINX=/usr/sbin/nginx
export BUILD=/absolute/path/to/clean-build-checkout
"$P" deploy/linux/sonora.py stage r1 --build "$BUILD" --manifest "$D/build-72/r1/manifest.json"
"$P" deploy/linux/sonora.py stage r2 --build "$BUILD" --manifest "$D/build-72/r2/manifest.json"
# 仅首次、无现行 Linux 指针的隔离演练槽：启动 R1，换 R2，杀掉自启 worker，验证回退，随后停机
"$P" deploy/linux/sonora.py drill r1 r2 --run first-02
# 刚才的演练已写入 current.json，可恢复前台服务
"$P" deploy/linux/sonora.py serve
```

另一个终端在仓库根目录、同一用户下：

```bash
P="$PWD/.local/b/mus068/venv/bin/python"
"$P" deploy/linux/sonora.py live
"$P" deploy/linux/sonora.py ready
```

live 核对回环 3308、8091、8081、5174 与 Nginx /live 204；ready 复核制品并从 5174 登录、鉴权搜索、双模式、内容、片段时间、Range 206、匿名 401 以及上传目录拒绝。成功仅输出 ok。就绪请求有真实模型开销。静态入口为 http://127.0.0.1:5174/music；worker 和 MySQL 不对外。非零退出查看当前 run 下的私有日志。只经 Nginx 使用 /api，禁止静态映射上传目录。

## 受控维护

在维护窗口停止前一个实例，以下命令分别运行，前台服务使用 Ctrl+C 或 SIGTERM 停止。首次部署不需要执行破坏性演练，可用 activate r1；确认 current.json 后用 serve 恢复。同一时刻只运行一套。

```bash
"$P" deploy/linux/sonora.py activate r1
"$P" deploy/linux/sonora.py activate r2
"$P" deploy/linux/sonora.py rollback
# 单独验收既有指针：启动、live、ready、正常停机、检查端口释放
"$P" scripts/verify_linux_restart.py
```

- `.local/b/linux/releases/<name>` 保留独立 JAR、dist、索引路径和摘要。stage 只能写新目录，失败后另取名字。每次启动验证内容，使用同一受信代码目录的 worker、离线资产和数据库；不会自动还原 Python 源码、数据库和权限。不要在运行中修改源码、制品或绑定。Linux 的 current.json 和 MUS-072 的开发指针不同，不同时启动。
- 仅在全链路成功后原子写入 `.local/b/linux/current.json`（active、previous）。就绪失败时尝试前一个已验版本，连续五次查询后才写回，清除失败候选，避免来回切换。两版失败、数据库退出或没有备用时退出，排查磁盘、日志、模型和授权后再启动。查看当前 run/events.json 核对实际版本，特别是自动回退时。维护期间会中断服务。
- 运行中每 30 秒主动检查。systemd 模板在 [deploy/linux](../../deploy/linux/sonora.service)，适用于专用普通用户的 ~/sonora 目录。将 runtime.env.example 复制到 .local/b/linux/runtime.env，填写本机绝对路径并 chmod 600。仅在前台 serve 通过并停止后手动安装用户服务：

```bash
install -D -m 0644 deploy/linux/sonora.service "$HOME/.config/systemd/user/sonora.service"
systemctl --user daemon-reload
systemctl --user start sonora
systemctl --user status sonora
"$P" deploy/linux/sonora.py ready
systemctl --user stop sonora
```

服务管理器只监督一个前台管理进程，后者分别启动 mysqld、worker、Java、Nginx；systemd 的 active 不等于应用 ready。没有自动开启自启动、TLS、公网访问、备份或云资源。可用性和限制见[本次实测](../verification/MUS-073.md)。
