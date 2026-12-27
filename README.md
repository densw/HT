# HT · Hosthatch

在一台新 VPS 上部署个人订阅、HTTPS 面板、流量与到期日同步、三种测速和东京节点。Windows 和 Mac 共用订阅 URL，无需克隆项目或运行部署脚本。

## 新 VPS 一键安装

以 root 身份 SSH 登录新 VPS，在 Bash 终端中执行一行。

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh)
```

**适用环境**　全新的 HostHatch Ubuntu 24.04 x86_64，具有公网 IPv4 和 IPv6，已安装 curl，可访问 GitHub、Ubuntu 软件源、Tailscale、PyPI 和 Let's Encrypt。默认节点标为东京。请先确认空闲端口并保留管理 SSH 入口。脚本不调整云防火墙。

| 开放范围 | 端口 | 用途 |
| --- | --- | --- |
| 公网 | TCP 80 | IP 证书申请和续签，保持可达 |
| 公网 IPv4 | TCP 8443 | HTTPS 面板和订阅 |
| 公网双栈及 Tailscale | TCP 443 | REALITY |
| 公网 | UDP 8443 / 8444 | Hysteria2 IPv4 / IPv6 |
| 公网双栈及 Tailscale | TCP 10443 和 10445 | AnyTLS 和 VLESS PQ |
| 公网双栈 | UDP 10444 | TUIC v5，Tail 节点经对应的 REALITY 中转 |
| 公网双栈 | TCP 和 UDP 10446 | Shadowsocks 2022 |
| 仅 Tailscale | TCP 2222 | 单独授权的 SSH 转发，无交互 Shell |
| 仅回环 | TCP 18797 | 本地 API，无需开放 |

## 网页初始化

1. 先[检查脚本](install.sh)并做好新机快照。在 SSH 终端确认签发证书的协议。安装程序准备环境和 HTTPS，输出有效期 20 分钟的专属链接。保持 SSH 连接，浏览器打开完整链接。刷新页面需要用终端里的链接重新打开。
2. 在网页点 **申请 API Key**，进入 [HostHatch 个人设置](https://console.hosthatch.com/users/profile/) 的 API Keys。为当前机器单独创建密钥，勾选 Read-only 并指定到期日。按控制台提示验证身份。复制仅显示一次的密钥，返回向导点击粘贴，或使用 Ctrl+V、⌘V、手机长按粘贴。只读与到期日由你在控制台确认，查询接口不提供这两项权限信息。
3. 查看各项目下的 VPS，核对项目、主 IPv4 和服务器 ID。仅允许绑定当前机器的公网主 IPv4，已有机器同时检查原 ID。未匹配或匹配多台时停止。确认单台 VPS 的用量、总额度和续费日，计量不混用其他服务器的流量池。
4. 点 **开始连接 Tailscale**，打开官方授权链接，选择目标网络。需要审批时请在 Machines 批准该 VPS。回到向导，等待双栈地址出现。电脑或手机也需登录同一网络。只有使用 SSH 转发节点时才需要勾选可信设备，可留空并稍后通过 `--authorize` 授权。
5. 设置 12 至 128 个字符的独立管理员密码。保存后回到 SSH 终端等待安装完成，私下保存面板和订阅链接。密钥经 HTTPS 交给当前 VPS，由 systemd-creds 加密保存。不要转发配置链接、密钥或订阅地址。若在提交前超时或断线，可重新执行安装命令。

## 网页管理

打开 https://你的公网IPv4:8443/ 使用管理员密码登录。旧面板链接会跳转到首页。Token 仅用于 /subscription，现有客户端无需更改订阅。退出登录或修改密码后，面板和管理设置同时退出。

在面板点击 **管理设置** 或直接打开 https://你的公网IPv4:8443/setup/ 。管理员密码与订阅链接独立，会话有效期 20 分钟。密码只保存加盐 scrypt 校验值，修改密码会退出所有会话。请使用唯一的长密码。

- 管理设置中的 **订阅地址** 支持复制默认、公网和内置 Tailscale 订阅地址。只有确认重置 Token 后，所有旧订阅地址才会立即失效。请在各设备上替换对应的订阅地址。重置不会修改节点凭据，已下载的配置仍可使用。
- 更换 API Key 时粘贴新的限期只读密钥，留空可沿用。选择项目和服务器，核对主 IP、用量和续费日期后保存。切换的是面板及订阅的账单来源，节点与实时网卡仍在原 VPS。
- 从公网打开管理页，确认重新登录 Tailscale，按官方链接授权原网络。过程中内网可能中断。若地址变化，管理页会提示，原订阅和 SSH 授权不会自动改写。
- 旧版首次升级尚无管理员密码，或忘记密码时，可通过以下 SSH 限时向导重新绑定本机账单并设置密码。日常管理不需要 SSH。

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --setup
```

## Windows 和 macOS

安装 Clash Verge Rev，在 **订阅 → 导入** 中粘贴一条 URL，启用该订阅并按需打开系统代理。面板顶部的 **Tailscale 配置** 可以复制前两种订阅。

| 选择 | 使用场景 |
| --- | --- |
| 公网订阅 | 新电脑直接使用。12 个公网节点，保留 695 条分流规则，无 SSH 私钥 |
| 内置 Tailscale 订阅 | 支持 Tailscale 的 Mihomo 内核。24 个节点及一个内置 Tailscale 出站 |
| 系统 Tailscale 订阅 | 已安装并登录官方系统客户端，使用 24 个节点的默认订阅 |

### 节点和策略

完整订阅包含 24 个节点、14 个策略组、695 条规则。每种协议按公网、Tailscale 排列，每行先 IPv4 再 IPv6，客户端应使用原始排序。REALITY、Hysteria2、AnyTLS、TUIC v5、VLESS PQ 各 4 个节点，SS2022 仅公网，SSH 仅 Tailscale。Hysteria2 和 TUIC 的 Tail 节点通过同地址族的 Tailscale REALITY 转发。内置订阅多出的 Tailscale 出站仅供链路使用。

原有 5 个策略组及默认首选项保持不变。要启用故障切换，在 Proxy 中选择 🟢 智能连接。客户端定期探测可用性，切换影响新连接。更新不会替换客户端已记忆的手动选择。

| 选择 | 工作方式 |
| --- | --- |
| 🟢 智能连接 | REALITY 优先，按顺序选可用节点，同协议先试 IPv4 |
| ⚡ 最低延迟 | 按 HTTP 响应时间选择，允许 15 毫秒差异 |
| 📥 高速下载 | 先试 Hysteria2、TUIC，按可用性回退。不会自动跑大流量吞吐测试 |
| 🛡️ 稳定优先 | TCP 优先 |
| 🌐 公网自动 / 🔗 Tail 自动 | 分别在各自网络内按延迟选择。纯公网订阅省略 Tail 组 |
| 🆘 应急连接 | 优先 SS2022 和 AnyTLS |
| 🔒 安全模式 | 先试 VLESS PQ，再试 REALITY |
| 🎮 游戏模式 | 先试 TUIC，再试 Hysteria2 等支持 UDP 的节点 |

小火箭可使用默认订阅。节点订阅与 iOS 路由配置分开管理，自动策略组由支持 Clash 策略的客户端执行。通过 Tailscale 访问私网需要先授权设备。旧内核或不支持新协议的客户端可在桌面面板的 Tailscale 配置中复制原 10 节点，或在默认订阅 URL 后附加 `&client=legacy`。已有 client 参数时替换它。仅需原有两个公网 IPv4 节点可用 `client=ipv4`。

面板的网络诊断分别显示浏览器通过当前路由访问 Cloudflare 的结果、VPS 的 DNS、IPv4 TLS 出口、负载与本机监听状态。浏览器可能经过代理，端口状态也不代表从外网能完成协议握手。请在实际客户端中复测。

### 内置登录

使用支持 [Tailscale 出站的 Mihomo](https://github.com/MetaCubeX/mihomo/blob/v1.19.33/adapter/outbound/tailscale.go)。首次导入后打开 Clash 信息级日志，测试一个 Tailscale REALITY 节点，搜索 Tailscale 登录网址，在浏览器中授权到与 VPS 相同的网络。授权后重新测试。每台电脑独立登录，订阅不下发共享 Tailscale 登录密钥。部分内核不支持此类型或不显示登录日志，可改用公网或系统订阅。SSH 节点还需要服务器端授权。

## 维护

以下命令在 VPS 的 root Bash 终端执行。再次运行默认安装命令不会覆盖已有订阅。

```bash
# 重新查看本安装器生成的私有链接
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --links

# 追加允许 SSH 转发的同账户设备，仅适用于本安装器新建的专用转发账户
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --authorize

# 检查 HTTPS、订阅、流量、桌面助手和服务状态
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --check

# 更新面板及采集服务，保留节点、密钥和 Nginx 配置
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --update

# 在已安装 python3-yaml、OpenSSL 和 ssh-keygen 的 Ubuntu 上演练配置生成
bash <(curl -fsSL https://raw.githubusercontent.com/densw/HT/main/install.sh) --dry-run
```

升级前需要在云防火墙和本机防火墙中放行新增端口。安装程序检查端口冲突，不改写第三方防火墙规则。新增协议使用独立的 ht-extra.service 和本机生成的凭据。首次生成的 /etc/ht-extra/server.json 和 /var/lib/clash-sub-api/extra.json 应与原订阅快照配套私密备份。二次更新不重置密钥。AnyTLS 和 TUIC 使用证书指纹校验。服务器本机可从源码目录运行 `python3 tests/probe_extra.py` 进行协议级 HTTPS 测试，该检查不覆盖外部线路。

更新前会备份应用和相关服务单元到 `/var/backups/hosthatch.*`。首次安装失败可能留下软件、证书或服务，排查后可恢复新机快照再试。演练不会申请真实证书、授权设备或验证公网端口。

账单在打开面板和每小时同步，采集失败时显示上次记录。HostHatch 返回的是合计用量，订阅用下载字段表示合计。服务器网卡统计单独计算。测速消耗流量，浏览器到外网的测速遵循当前设备的 VPN 和分流设置。

### 采集来源与密钥轮换

每次采集使用一次 [Get a server](https://docs.hosthatch.com/api/servers/#get-a-server) 请求，读取单台 VPS 的 used_gb、allocated_gb 加 extra_gb 和 billing.next_due_date。GB 仍按十进制换算，续费日仍按北京时间当日结束换算。字段缺失、密钥过期或请求失败时保留上次成功值。只读权限与过期日请在 [官方密钥设置](https://docs.hosthatch.com/api/authentication/) 中核对。

轮换密钥或升级旧采集器时，在已更新的 VPS 上以 root 执行下方命令。首次从 Cookie 迁移时需要旧会话仍有效，脚本会重新读取后台，对比用量、额度和续费日期，完全一致才切换。新密钥首次采集失败时恢复之前的凭据。轮换成功后再撤销旧 API Key。

```bash
python3 /opt/clash-sub-api/hosthatch_migrate.py
```

## 项目结构

- `install.sh` 下载固定提交并校验 SHA-256。修改部署内容后需先提交源码，再更新入口内的提交号和压缩包摘要。
- `app/` 包括网页、订阅 API、测速和账单采集。
- `deploy/` 包括首次安装、生成密钥、授权、升级和检查。安装时下载上游 Mihomo v1.19.33 与 Hysteria v2.13.0，校验摘要后使用。
- `templates/` 包括 Nginx、systemd 及无凭据节点和规则模板。
- `desktop/` 包括系统 Tailscale 的可选助手。
- `tests/` 包括订阅回归测试和临时配置演练。
