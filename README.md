# WebAGY

**在 Gemini 网页里提出任务，在自己的 Windows 电脑上查看它读了什么、改了哪里、测试过没有。**

WebAGY 是个人使用的 Windows 工作台和 MCP 服务。Gemini 通过 Google 的自定义关联应用调用你授权的工具。你继续在网页里聊天，电脑负责读取文件、运行受限测试、展示差异和保留记录。无需 Gemini API Key，也不需要让另一个编程助手转发请求。

[**下载 Windows x64 安装器**](https://github.com/myklovenyzforever/WebAGY/releases/download/v0.17.0/WebAGY-Setup-0.17.0.exe)　·　[便携 ZIP](https://github.com/myklovenyzforever/WebAGY/releases/download/v0.17.0/WebAGY-0.17.0-windows-x64.zip)　·　[校验值](https://github.com/myklovenyzforever/WebAGY/releases/download/v0.17.0/SHA256SUMS.txt)　·　[完整安装教程](docs/安装与首次使用.md)　·　[更新记录](CHANGELOG.md)

![WebAGY 工作台按问题和轮次展示读文件、测试和复用的结果](docs/images/natural-turn.png)

*这些截图来自实际 Windows 工作台，使用合成项目、问题和账号状态。顶栏数字用于演示。*

## 第一次使用

**先看 Gemini 的设置里有没有 Custom apps，再准备域名。** 云端调用需要个人账号具备此入口，并准备一个自己控制的 Cloudflare 域名和未使用的一级子域名。没有入口也能在本机打开工作台、查看离线示例。[Google 资格和关联步骤](https://support.google.com/gemini/answer/17209137?hl=en)

| 步骤 | 你来做 | WebAGY 负责 |
| --- | --- | --- |
| 1　安装 | 下载同版校验表并核对，双击 `WebAGY-Setup-0.17.0.exe` | 安装到当前用户目录，建立快捷方式，登记 Chrome 通信宿主，检测运行环境 |
| 2　创建入口 | 输入临时 Cloudflare API Token 和专用子域名，核对预览后确认 | 查找 Zone、检查 DNS 冲突、创建隧道、转发规则和 CNAME，加密保存隧道专用凭据 |
| 3　同步界面，可跳过 | 在 Chrome 加载向导指向的 `companion`，按需批准站点权限 | 同步可见对话和官方用量卡片，按证据归类本机调用 |
| 4　关联 Gemini | 启动隧道，生成一次性码，在 Gemini 添加向导复制的 `/v4/mcp` 地址 | 处理 OAuth 动态注册，显示授权状态。连接码仅填在自己的授权页 |
| 5　验证 | 创建只读示例，在网页用 `@` 选择 WebAGY，发送示例任务 | 只开放一行合成数据。读回后在工作台核对样本编号和压力 |

**安装器未做代码签名。** 若遇 SmartScreen，先核实来源和 [SHA-256](https://github.com/myklovenyzforever/WebAGY/releases/latest)，不要关闭系统保护。Windows x64 版已带 Python 3.13、WebView2 SDK、WASI 和 cloudflared。WebView2 Runtime 缺失时会调用微软引导程序联网安装。无需 Office、系统 Python 或预装 Cloudflare CLI。项目用到的 Node.js、Git、GitHub CLI 和第三方依赖仍按需准备。

![首次使用向导，检测工作台组件与可选工具](docs/images/onboarding.png)

完整步骤、权限清单、命令行校验、扩展加载、旧版本迁移和卸载见 **[从下载到第一次只读调用](docs/安装与首次使用.md)**。使用便携版请先完整解压，双击 `WebAGY.exe`。GitHub 自动生成的 Source code 压缩包不含 Windows 程序。

## 用它完成一个任务

例如，你正在查一份吸附模拟程序中的单位错误。准备好自己的测试项目，先开放需要的范围，再在普通 Gemini 对话中选中 WebAGY 发送以下任务。替换示例路径即可。

> 先读 D:/Demo 的 README、单位换算代码和测试。用项目环境运行 pytest，复现 100 kPa 换算出错的问题。只修正单位换算，不改测试或数据。用受测补丁提交，通过后从磁盘复测，告诉我前后通过数和改动文件。不联网，不安装依赖。

工作台可以在同一窗口对照两条任务、阅读不同版本的文件，也可以查看单轮调用、展开日志和检查修改。网络响应时间、工具调用上限和网页端确认由 Google 决定。

![双窗格对照任务与 Python 文件](docs/images/split.png)

| 常见工作 | 能力与边界 |
| --- | --- |
| 查代码、读资料 | 查看已授权目录、搜索文本、检查 Git 状态和差异。重要文件先用副本 |
| 修改与验证 | 可执行精确写入，也可选择受测补丁。后者先在隔离副本跑指定检查，成功后才发布。普通直接写入会改原件 |
| 复现工程问题 | 检测可用 venv、Conda、Python 包和 node_modules，支持受限 pytest、npm 测试和构建。没有任意宿主 Shell |
| 查看任务过程 | 分轮显示调用、变更和测试结果。重试命中执行保护时显示复用。未改变输入而确需再次执行，可在支持的已完成记录上右键放行下一次 |
| 多对话并行 | 一般不需粘贴任务路径或打印回执。自动推断有单独标记，证据不足保留未归属。多对话共享已授权目录时，分组不隔离磁盘内容 |

![在工作台审阅代码、定位行号并查看测试输出](docs/images/editor.png)

## 连接和数据边界

- **你保有开关。** 初次安装不开放磁盘。在「这台电脑」选择关闭、只读或读写。关闭工作台窗口可能保留后台连接。要中断公网访问，请点「停止隧道」。
- **工具返回值会离开电脑。** 连接经自己的 Cloudflare Tunnel，返回给 Gemini 的文件内容和工具结果会发送到 Google。未经许可的论文、密钥和敏感项目应留在本地。
- **可选扩展**不读取 Cookie、不代发消息、不替你确认授权。用量同步依赖官方页面可见的数据。拒绝站点权限仍可使用 MCP。
- **已有用户**可继续使用原 v4 连接。安装器不会接管旧便携目录、替换别的副本的浏览器宿主或自动迁移授权。请先阅读[迁移与卸载说明](docs/安装与首次使用.md#更新停止与卸载)。

## 进一步阅读

| 想了解 | 文档 |
| --- | --- |
| 怎么装、怎么停、出了错怎么看 | [安装与首次使用](docs/安装与首次使用.md) · [日常连接与停用](docs/日常连接与停用.md) · [接入与权限](docs/接入与权限.md) |
| 如何给 Gemini 适当权限 | [这台电脑](docs/这台电脑.md) · [免导入开发](docs/免导入开发.md) · [安全与隐私](SECURITY.md) |
| 如何使用项目环境及连续验证 | [本机项目环境](docs/本机项目环境.md) · [连续开发与测试](docs/连续开发与测试.md) |
| 为什么有些调用无法归类 | [对话与轮次](docs/对话与轮次.md) · [架构与风险](docs/架构与风险.md) |
| 从源码构建或复核测试 | [构建指南](docs/从源码构建.md) · [验收记录](docs/验收.md) · [v4 工具定义](docs/MCP-tools.json) |

WebAGY 是独立个人项目，与 Google、Cloudflare 和 OpenAI 无隶属关系。使用 Google 官方 MCP 接口不代表整个应用获得平台认证。代码编辑器使用随包的 [CodeMirror 5](https://github.com/codemirror/codemirror5)，许可见 `ui/codemirror.mjs`。运行库版本与第三方声明见发行包 `runtime/THIRD-PARTY.json`。随包 [cloudflared 2026.12.2](https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2) 的许可见 [Apache 2.0](docs/cloudflared-LICENSE.txt)。
