# 安全边界

本项目只适合运行你信任的程序。请从[官方网站](https://linux.weixin.qq.com/)取得微信包，从[项目发布页](https://github.com/hanger-source/linux-app-on-hl/releases)取得安装器。校验摘要可以发现字节变化，不能代替对发布者的信任。

## 安装时

- 安装器以当前用户身份运行。它检查微信包的 SHA-256、包名、架构和版本，只解开程序和图标。不会执行 Debian 安装脚本，不会上传微信包。
- 适配包包含以当前用户身份运行的脚本。安装器只使用本次 Release 固定的地址和摘要，在解包前验证文件。可以单独下载 `*-profile.tar.gz` 进行审阅。
- 首次安装下载预编译组件，核对固定摘要并检查 Node 与 Xpra 的供应商签名。项目自身的原生代码使用本地签名，尚无 Developer ID 签名或 Apple 公证。不要为安装本项目而关闭系统安全保护。
- 运行库位于个人目录。能在同一用户身份下修改该目录的程序，也可能改变应用行为。只用可信安装器，避免把这个目录设为共享可写。

## 运行时

- hl 的 `--isolated` 和只读路径绑定限制 Linux 程序可见的文件。微信可以写入自己的用户目录、临时目录和共享内存。显示服务使用独立的临时目录，输入法单独保存词频。它们以同一位 macOS 用户的身份运行。
- Linux 微信可以联网。会话只读使用宿主的 DNS 配置、证书包和时区，安装器不改系统代理或防火墙。
- Xorg 关闭 TCP 监听，每个会话使用单独的 X11 认证文件。Xpra 使用私有 Unix 套接字，禁用文件传输、远端命令和 URL 打开。正常运行期间，复制的文字、图片可能在微信与 Mac 之间双向传递。避免在会话中复制敏感信息。
- WMPF 辅助程序以 `--no-sandbox` 运行。Linux Xpra 的解析线程无法在当前 hl 中加载 seccomp 过滤器。程序能启动不代表这些防护已经生效。不要用它隔离来历不明的程序、附件或网页。

## 诊断和报告

默认错误摘要位于 `~/Library/Logs/Linux App on HL/wechat/last-failure.json`。它可能包含时间、进程号、退出状态、信号、模块和偏移量。诊断开关会增加本地记录，请先检查内容。

只提交复现步骤、脱敏后的错误类别、组件版本和 macOS 版本。请勿公开聊天内容、账号、联系人、二维码、剪贴板、认证文件、完整用户目录或原始转储。安全问题优先通过仓库的私密漏洞报告渠道提交。如果该渠道不可用，请先向维护者索取私密联系方式，公开讨论中仅说明受影响的组件。

## English summary

Use trusted software only. This app runs as your macOS user. The guest can access the network and exchange clipboard text and images with macOS. Read-only mounts and private session sockets limit exposure, but WMPF uses `--no-sandbox` and Xpra's parser seccomp filter is unavailable. Project binaries are signed ad hoc and have not been notarized by Apple. Do not disable system protections. Keep security reports private and remove credentials, personal data and chat content from diagnostics.
