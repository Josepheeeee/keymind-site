# KeyMind v2.0 单机部署手册

**未公开发布。** 适用于 Ubuntu 22.04 64 位、2 vCPU、2 GiB RAM、5 Mbps 峰值带宽、40 GiB ESSD（`ecs.e-c1m1.large` 档）。本包只有模板。真实首发资料、真人验收、发布授权和主机操作需单独完成。依据[部署设计](../docs/technical/08-部署运维与CICD设计.md)、[维护手册](../docs/上线与维护.md)与 [PRD](../docs/PRD.md)。

所有尖括号内容均为占位符。只在受控环境替换，勿把地址、域名、实例标识、密钥或数据写回仓库。服务器标识只记在已忽略的 `.local/ecs-server.md`，不随产物传输。下文用 Bash，分阶段执行，任一步失败即停止放量。

## 1. 在 CI 或开发机制作候选包

1. 在独立发布候选中按[维护手册第 1 节](../docs/上线与维护.md)清理测试录音和 `TEMP_TEST_ONLY`。移除 `voice_review_temp.py`、`api.py` 的注册块、前端回听抽屉及入口、录音徽章、样式和对应测试段。保留正常语音与播放互斥。当前开发源码仍含临时工具，不能原样上线。
2. 用 Node 24、pnpm 11 和 Python 3.12 执行维护手册第 2 节门禁，含双宽度 Playwright。正式候选另做受控真模型冒烟、真人验收和 V09 全量核验。**禁止在 2C2G 生产机上跑 Node 构建、Playwright、采集或本地模型训练。**
3. 以干净 Linux 工作区为例，构建一次，测试与发布复用同一份 `frontend/dist`。禁止注入前端密钥。只打包以下白名单，检查归档清单，排除本机配置、凭据、缓存及样例。跨平台传输保留脚本 LF 换行。

```bash
set -euo pipefail
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run build
test -s frontend/dist/index.html
if grep -rFq TEMP_TEST_ONLY backend/presentation frontend/src; then exit 1; fi
test ! -e backend/presentation/voice_review_temp.py
test ! -e frontend/src/features/voice-review
tar --exclude=__pycache__ -czf keymind.tar.gz deploy frontend/dist \
  backend/{application,domain,infrastructure,presentation} \
  backend/composition.py backend/release.py backend/requirements.txt
tar -tzf keymind.tar.gz
sha256sum keymind.tar.gz
```

通过受控通道把包传到 `<SERVER_IP>` 的私有暂存目录，独立传递校验值。以下维护步骤由有授权的管理员在专用主机的 root Bash 中执行。服务进程始终使用 `keymind`。先备份现有配置，保持当前 SSH 会话，准备云控制台救援入口。

## 2. 初始化专用主机

先在云安全组将 SSH 22/tcp 限于管理来源。仅验收来源可访问 80/443，禁止外部访问 8788。安装 Nginx 可能自动启动默认站点。确认系统盘和备份后，在包含归档的目录执行。

```bash
set -euo pipefail
umask 027
printf '%s  keymind.tar.gz\n' '<EXPECTED_SHA256>' | sha256sum -c -
stage=$(mktemp -d)
tar --no-same-owner --no-same-permissions -xzf keymind.tar.gz -C "$stage"
cd "$stage"
bash deploy/scripts/setup_ubuntu22_2c2g.sh --dry-run
```

[初始化脚本](scripts/setup_ubuntu22_2c2g.sh)的演练仅显示计划。实装前审核软件源。已提供系统可用的 `python3.12`、`venv` 和 `ensurepip` 时省略 `--with-deadsnakes`。若默认源无对应包，可显式批准该 PPA，或先由维护方用 uv/pyenv 准备受控的系统级解释器并加入管理员 PATH。不要替换系统 Python，也不要依赖受 `ProtectHome` 隔离的家目录。

```bash
bash deploy/scripts/setup_ubuntu22_2c2g.sh --with-deadsnakes --enable-ufw
python3.12 -V
swapon --show
sysctl vm.swappiness
ufw status verbose
df -h /
journalctl --disk-usage
```

- 脚本安装 Nginx、UFW、curl、logrotate 等。无活动交换区时建立 2 GiB `/swapfile` 或复用安全的已有交换文件，设置 `vm.swappiness=10`。交换区只用于缓冲峰值。
- 默认添加 22/80/443 TCP 规则。`--enable-ufw` 仅在确认 SSH 配置和监听为 22 时启用。遇到定制规则或非标准 SSH 时保留原入口，先手动放行实际管理端口并核对云安全组，再人工启用。始终用第二个 SSH 会话验证后才断开原会话。已有自定义策略不可重置。
- 代码、前端及正式快照由维护方持有。`/srv/keymind/releases` 为 `root:keymind 2750`，新建文件继承组。维护命令统一 `umask 027`，避免原子替换 `current.json` 或 `revoked.json` 后服务无法读取。`/etc/keymind` 为 `root:root 0750`。持久写入仅开放反馈和向量缓存两个目录。

## 3. 安装独立代码版本和配置

每次用新的 `<BUILD_ID>`，只含字母、数字、下划线或连字符。后续发版复用已初始化的主机，重新校验并解包到新 `stage`，保留上一可用代码及其虚拟环境。优先使用经 CI 验证的 Linux 预编译 wheel，缺包时在构建机解决。

```bash
build='<BUILD_ID>'
[[ "$build" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 1
app="/opt/keymind/$build"
test "$build" != current
mkdir -m 0750 "$app"
cp -R "$stage"/{backend,frontend,deploy} "$app/"
cd "$app"
python3.12 -m venv .venv
py="$app/.venv/bin/python"
"$py" -m pip install --only-binary=:all: --no-cache-dir -r backend/requirements.txt
"$py" -m pip check
chown -hR root:keymind "$app"
chmod -R u=rwX,g=rX,o= "$app"
ln -sT /var/lib/keymind/feedback "$app/.local"
test -s frontend/dist/index.html
test ! -e .env
```

[存储层](../backend/infrastructure/store.py)固定使用代码根下 `.local/feedback.db`。每版链接整个目录，保证 SQLite 辅助文件可写且切换代码后工单仍在。不要携带开发机的 `.local`，也不要在反馈目录放样例库、撤销清单或录音。向量缓存单独写入 `/var/cache/keymind/vectors`。

首次安装[环境模板](env.example)，后续只审查差异。用受控编辑器或密钥管理器填写生产配置，禁止通过命令行、前端、日志或仓库传递密钥。不要将环境文件作为 shell 脚本执行。

```bash
envfile=/etc/keymind/keymind.env
if [[ ! -e "$envfile" ]]; then install -o root -g root -m 0600 deploy/env.example "$envfile"; fi
editor "$envfile"
chown root:root "$envfile"
chmod 0600 "$envfile"
if grep -Eq '^[^#]*<[A-Z_]+>' "$envfile"; then echo '仍有占位符，停止'; exit 1; fi
grep -qx 'KEYMIND_VOICE_LOG=0' "$envfile"
grep -qx 'KEYMIND_SNAPSHOT_DIR=/srv/keymind/releases' "$envfile"
```

- 必须替换全部 `<CHANGE_ME>`，不启用的可选项保留等号、清空值。生产强制 `KEYMIND_VOICE_LOG=0`，空串或缺省会开启留存。切换后重启。系统服务从 `EnvironmentFile` 读取配置。
- 2C2G 默认开启 DashScope 云端 ASR，使用 `qwen-audio-3.1-asr-flash-streaming`。确认音频外发告知、地域、凭据、热词权限与费用。无云端授权时设 `KEYMIND_VOICE=0` 并清空未用的密钥，验收模式改用 `none`。向量和重排也需先确认内容外发权限。

## 4. 独立发布数据快照

准备维护手册第 3 节规定的独立私有输入目录和同版媒体。对照冻结清单逐版本复核官方价、实物图、实播录音、声级、适用曲线及知识出处。任一缺项、模拟样本或未经授权的来源均阻断首发。命令应串行执行，避开服务高峰。维护进程需显式指定快照根目录。

```bash
cd "$app"
umask 027
root=/srv/keymind/releases
export KEYMIND_SNAPSHOT_DIR="$root"
src='<PRIVATE_INTAKE_DIR>'
rev='<REVISION>'
inputs=("$src/frozen.json" "$src/evidence.json" "$src/knowledge.json")
"$py" -m backend.release check "${inputs[@]}"
"$py" -m backend.release build "${inputs[@]}" "$root" "$rev"
"$py" -m json.tool "$root/$rev/report.json"
```

修订号为 1–64 个小写字母、数字、下划线或连字符，以字母或数字开头，禁止 `sample` 前缀。构建创建不可覆盖的新目录，尚未切换指针。人工核对 `report.json` 的 `revision`、版本清单、品类、摘录数和摘要，记录当前代码链接及旧指针。V09 和真人验收通过、获得发布授权并暂时限制流量后才执行切换。

```bash
"$py" -m backend.release switch "$root" "$rev"
runuser -u keymind -- test -r "$root/current.json"
runuser -u keymind -- test -r "$root/$rev/catalog.db"
runuser -u keymind -- test ! -w "$root"
```

数据单独发版时使用现行代码及其虚拟环境，跳过代码链接变更，重启并重复第 5、6 节核验。代码单独发版时保持原指针，`rev` 取已审核的现行修订。`switch` 和 `rollback` 均不热切库。

## 5. 启动单进程服务并核验回环

检查[服务单元](systemd/keymind.service)与原配置差异，留存私有备份。用同一文件系统上的临时链接切换代码。更新时先排空连接，重启会丢失进程中的轮次、续读状态和一次性语音票据。固定 `--workers 1`，禁止多副本与热重载。

```bash
cd "$app"
ln -sT "$app" /opt/keymind/current.next
mv -Tf /opt/keymind/current.next /opt/keymind/current
install -m 0644 deploy/systemd/keymind.service /etc/systemd/system/keymind.service
systemd-analyze verify /etc/systemd/system/keymind.service
systemctl daemon-reload
systemctl enable keymind
systemctl restart keymind
systemctl is-active keymind
mode=cloud
verify() {
  "$py" deploy/scripts/verify_release.py --base-url "$1" \
    --expected-revision "$rev" --expect-voice-mode "$mode" --timeout 10
}
loop=http://127.0.0.1:8788
curl -fsS --retry 30 --retry-delay 2 --retry-connrefused --max-time 5 \
  "$loop/api/v1/features" -o /dev/null
verify "$loop"
curl -fsS "$loop/api/v1/features" | "$py" -m json.tool
```

`is-active` 仅表示进程状态。首次启动需校验媒体和加载依赖，上面的 curl 会限次重试。失败时查看 `journalctl -u keymind -n 80 --no-pager`，修复后重新核验，失败期间不要放行。`mode` 按配置选择 `cloud`、`local` 或 `none`，关闭语音时接口返回 `voiceMode=null`。

## 6. 接入 HTTPS 并完成放行检查

使用已签发、匹配 `<DOMAIN>` 的完整证书链与私钥，配置受控的续期任务。以下为首次安装，替换[反代模板](nginx/keymind.conf)中所有域名占位符。确认 DNS 指向正确，专用主机如有默认站点，先核对并停用默认链接。此模板全站 HTTP 跳转，证书可用 DNS 验证方式签发。

```bash
install -d -m 0700 /etc/keymind/tls
install -m 0644 '<FULLCHAIN_PATH>' /etc/keymind/tls/fullchain.pem
install -m 0600 '<PRIVATE_KEY_PATH>' /etc/keymind/tls/privkey.pem
domain='<DOMAIN>'
site=/etc/nginx/sites-available/keymind.conf
sed "s/<DOMAIN>/$domain/g" deploy/nginx/keymind.conf > "$site"
ln -s "$site" /etc/nginx/sites-enabled/keymind.conf
nginx -t
systemctl enable --now nginx
systemctl reload nginx
verify "https://$domain"
```

后续更新保留站点链接，替换证书或配置后均先 `nginx -t` 再重载。验证自动续期确实更新了这两份文件。不要将仓库、`public/`、数据目录或密钥设为站点根。禁止在 CDN 上缓存或合并 SSE 响应。

**每次发布、重启或回退都必须逐项检查，任一失败即保持隔离。**

- [ ] 已移除 `TEMP_TEST_ONLY` 回听模块、注册和前端入口，生产 `KEYMIND_VOICE_LOG=0`。直接连接后端和经过代理的 `GET /api/v1/dev/voice-traces` 均返回 404。只测 Nginx 会掩盖误注册。
- [ ] [verify_release.py](scripts/verify_release.py) 在回环及 HTTPS 两端都退出 0。确认 `/api/v1/features` 为 200 JSON、`Cache-Control: no-store`、`simulatedCatalog=false`、`voiceLog=false`、正式 `catalogRevision` 与审核报告相符，首页为 200 HTML。手动核对 `agent`、`voice`、`voiceMode`、`voiceModel`，真实能力需另做冒烟。
- [ ] 从允许的外部验收机再跑一次下面的命令。核对 HTTP 跳转和 TLS，POST 无同源错误，SSE 逐段到达，语音 WS 升级、识别和取消正常，媒体拖动返回 206、`Accept-Ranges` 与 `nosniff`。
- [ ] 复核 V01–V10 适用场景，包括三品类浏览、零结果与恢复、双列对比和换位、试听、加购、知识引用回查及反馈持久化。记录证据与回退目标，确认授权后再开放 80/443。仓库推送与网站发布分别登记。

```bash
python3.12 deploy/scripts/verify_release.py --base-url 'https://<DOMAIN>' \
  --expected-revision '<REVISION>' --expect-voice-mode cloud
```

## 7. 值守与快速回退

- `MemoryHigh=1200M`、`MemoryMax=1536M`、CPU 配额 150%，给系统和 Nginx 留出余量。观察 `systemctl show keymind -p MemoryCurrent -p NRestarts`、`free -h` 和 `vmstat 1`。持续换页或异常重启先限流、降级。5 Mbps 为整机峰值，错峰传输媒体与备份，实测并发试听和首屏延迟。
- 每日看 `df -h /`、`df -i /`、`journalctl --disk-usage` 和 `du -sh /srv/keymind/releases /opt/keymind /var/lib/keymind/feedback /var/cache/keymind/vectors /var/log/nginx`。脚本为整机 journald 配置持久日志 300 MiB、预留 2 GiB、内存日志 64 MiB。检查 `logrotate.timer` 和 `/etc/logrotate.d/nginx`。磁盘使用率达到 80% 时暂停构建并清理已核实的旧产物。保留当前版、上一可用版和撤销清单。用 SQLite 在线备份或停写后备份工单，定期演练恢复。备份应加密、受限并异机存放。
- 故障时先收紧安全组限制流量。仅语音异常设 `KEYMIND_VOICE=0`，向量异常清空 `KEYMIND_EMBEDDING_MODEL`，对话异常清空 `KEYMIND_MODEL`，重启并按新预期核验。配置有误恢复受控备份，始终保持留存关闭。

以下命令在维护 shell 中按故障类型**择一**执行。重新登录时先恢复上下文。

```bash
set -euo pipefail
umask 027
cd /opt/keymind/current
py="$PWD/.venv/bin/python"
root=/srv/keymind/releases
export KEYMIND_SNAPSHOT_DIR="$root"
cat "$root/current.json"
```

**撤销单条知识来源**。执行后立即复核历史引用返回 404、SSE 重读及新问答不再引用。无需重启，跨修订生效。绝不恢复旧 `revoked.json`。

```bash
"$py" -m backend.release revoke "$root" '<SOURCE_ID>'
runuser -u keymind -- test -r "$root/revoked.json"
```

**回退快照**。确认 `previous` 是上一可用正式修订。回退失败或首次上线无旧版时暂停对外访问，禁止使用 `.local/sample.db`。若遗留 `.maintenance`，先确认无并发维护进程再处理。

```bash
"$py" -m backend.release rollback "$root"
cat "$root/current.json"
systemctl restart keymind
```

**回退代码**。确认上一版兼容当前快照与反馈表，并在需要时恢复配套单元及环境配置。若涉及表结构变化，先在隔离备份上演练。

```bash
old='/opt/keymind/<PREVIOUS_BUILD_ID>'
test -x "$old/.venv/bin/uvicorn"
ln -sT "$old" /opt/keymind/current.next
mv -Tf /opt/keymind/current.next /opt/keymind/current
systemctl daemon-reload
systemctl restart keymind
```

回退或降级后重新进入 `/opt/keymind/current`，按目标报告重设 `rev` 和 `mode`，重复第 5、6 节的回环、HTTPS 与人工检查，确认已撤销来源仍被禁用后再恢复流量。
