# 安全说明

仅运行你信任的应用。请从应用提供方获取原始安装包，从[项目发布页](https://github.com/hanger-source/linux-app-on-hl/releases)获取安装器，并查看对应适配包的权限和已知限制。

## 安装时

- 安装器在本机用软件包的 SHA-256 匹配适配包，核对 Debian 包名、架构和版本，再提取指定的程序和图标。它不会上传应用安装包或执行 Debian 安装脚本。
- 适配包包含以当前用户身份运行的脚本。可在安装前下载对应的 `*-profile.tar.gz`，审阅 `profile.json`、会话脚本和路径挂载规则。校验摘要能发现文件变化，不能代替对发布者的信任。
- 安装器按固定摘要校验新下载的依赖，并检查新下载的 Node 与 Xpra 安装包的供应商签名。升级时根据安装记录复用未变的本地文件，不再逐包计算摘要。请勿手工覆盖安装目录里的程序或依赖。项目自身的原生代码使用本地签名，未获 Developer ID 签名或 Apple 公证。请勿为安装本项目而关闭系统安全保护。
- 多个应用可以引用同一版本的运行环境。能修改该环境的程序也可能改变使用它的应用行为。请保留运行环境在个人目录下的访问权限，避免向其他用户开放写入。

## 运行时

- 启用 `nativeMedia` 的应用以安装后的 Mac 应用身份申请摄像头和麦克风权限。权限范围包括该应用会话内可访问摄像头或音频服务的子进程。应用可以自行请求采集，已授权后也可以再次使用设备。应用如何保存或传送取得的内容由应用自身决定。
- 音视频接口仅用本机套接字、管道和共享内存传输数据。音频服务按会话隔离，无网络监听。桥接组件不把音视频内容写入文件或诊断日志。

- 适配包可以携带随应用签名的 Mac 动态库。这些组件以当前用户的权限运行，请核实来源后再安装。

- 启用 GPU 的适配包使用独立的本机会话套接字传递图形命令，并通过共享内存和 Metal 呈现窗口。安装器按清单校验下载的 MoltenVK 软件包，提取动态库及许可。图形助手和窗口组件均以当前用户身份运行。

- 各应用使用独立的进程、数据路径和显示会话，宿主进程以同一位 macOS 用户的身份运行。hl 的 `--isolated` 和路径绑定控制 Linux 程序可以访问的目录。具体读写范围由适配脚本决定。
- 接入系统字体的应用只读访问 CoreText 选出的系统西文字体、斜体和苹方的本机缓存副本。缓存目录仅当前用户可访问。运行包不分发这些字体，应用无法通过该挂载访问宿主字体目录或个人安装的字体。
- 当前发布的会话允许联网，并读取宿主的 DNS 配置、证书包和时区。安装器不修改系统代理或防火墙。
- 适配包通过 `fileAccess` 启用文件操作。打开文件仅授予读取权限，保存会允许应用写入或替换目标。选择文件夹并同意读写后，应用可以修改和删除其中的内容。只需要一个文件时，请直接选文件。应用可以将有权读取的内容复制到自己的数据目录或通过网络发送。
- 文件请求使用每个会话独立的 D-Bus 和本地 Unix 套接字。Finder 只接受应用私有主目录和本次选择范围内的本地文件 URI。映射记录含宿主路径，存放在临时会话目录内，应用退出后随会话目录移入废纸篓。请勿公开该目录。
- 允许通知后，Linux 应用提交的标题、正文和按钮文字会交给 macOS，可能显示在锁屏上。可在系统通知设置中限制预览。通知通道不读取应用指定的图标和声音文件，诊断日志不记录通知内容。适配脚本可传入 `notifications: false` 关闭通知。
- 接入桌面接口的应用默认可通过会话总线请求 Mac 默认浏览器打开 HTTP 和 HTTPS 链接，无需再次确认。应用也可以主动发起请求。Mac 端拒绝本地文件、自定义协议和含用户名或密码的地址。链接中的查询参数和片段会交给浏览器，可能进入浏览历史。桌面接口不会把网址写入诊断日志。适配脚本可用 `openBrowser: false` 关闭此功能。
- Xorg 关闭 TCP 监听，每个会话使用独立的 X11 认证文件。Xpra 通过私有 Unix 套接字通信。Xpra 自身的文件传输、远端命令和 URL 打开保持关闭，允许文字和图片在应用与 macOS 之间双向复制。运行过程中请留意剪贴板上的敏感信息。
- 当前 hl 环境无法加载 Xpra 解析线程的 seccomp 过滤器。部分适配还会以 `--no-sandbox` 启动辅助程序，详见[对应版本的说明](https://github.com/hanger-source/linux-app-on-hl/releases)。不能依靠目录隔离来安全运行不可信的程序、附件或网页。

## 诊断和报告

适配包可以在 `~/Library/Logs/Linux App on HL/<应用标识>/` 保存诊断摘要。日志可能包含时间、进程号、退出状态、信号、模块和偏移量。调试开关会增加本地记录，请先检查内容。

公开报告只需提供复现步骤、脱敏后的错误类别、应用和组件版本、macOS 版本。请勿公开账号、应用数据、剪贴板内容、认证文件、完整用户目录或原始转储。安全问题优先通过仓库的私密漏洞报告渠道提交。如果该渠道不可用，请先向维护者索取私密联系方式，公开讨论中仅说明受影响的组件。

## English summary

Native media permissions apply to the installed app, including processes in its session that have access to the media endpoints. Once authorized, the app can request capture again and can store or transmit the data it receives. The bridge uses local sockets, pipes and shared memory. It does not save or log media content.

Use trusted applications and profiles. Profile scripts and any bundled Mac libraries run as your macOS user. The guest can access the network and exchange clipboard text and images with macOS. Per-app data directories and private display sockets limit exposure. The Xpra parser thread cannot load its seccomp filter under hl. A profile may use `--no-sandbox` for a helper process. See the [release notes](https://github.com/hanger-source/linux-app-on-hl/releases) for application-specific restrictions.

GPU-enabled profiles send graphics commands over a per-session local socket and use shared memory and Metal to present windows. The installer verifies the pinned MoltenVK archive and extracts the library and license. The GPU worker runs as the current user.

Opening a file grants read access for the session. Saving can overwrite the destination. A folder grant allows changes and deletion throughout that folder. Apps may copy or transmit data they can read. Finder requests are limited to the app's private home and current selections. Session records containing host paths move to the Trash on exit.

Apps using the desktop portal can ask the Mac default browser to open HTTP and HTTPS links without a separate prompt. Query strings and fragments go to the browser and may appear in its history. Profiles can disable browser requests with `openBrowser: false`.

Once authorized, notification titles, bodies and button labels go to macOS. Limit lock screen previews in System Settings. The bridge ignores guest icon and sound file paths and keeps notification content out of diagnostics. Profiles can disable notifications with `notifications: false`.

The installer verifies new downloads. Upgrades trust the local files identified by installation receipts without hashing every dependency again. Keep the installed bundles and private runtime directories protected from modification.

Project binaries are signed ad hoc and have not been notarized by Apple. Keep system protections enabled. Report security issues privately and remove credentials, personal data and application content from diagnostics.
