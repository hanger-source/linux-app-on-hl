# 在 hl 中共享屏幕并接入 Chrome 远程桌面

**设计讨论稿，尚未实现。** 先让支持 Linux 桌面门户的应用能共享用户选中的 Mac 窗口或显示器，再让 Chrome Remote Desktop（CRD）复用这套能力。希望手机和浏览器能通过 Google 的设备列表连接，保留熟悉的配对体验，同时让采集、编码和传输尽量原生运行在 ARM64 上。

## 先分清要共享的画面

| 使用场景 | 从哪里取画面 | 允许的操作 |
| --- | --- | --- |
| 在 Linux 浏览器或会议应用里演示 Mac 窗口 | macOS 选择器授权的单个窗口或显示器 | 默认只看，演示者可以随时停止 |
| 从远端操作某个 hl 应用 | 限定在该应用的显示会话内，验证主窗口、弹窗和菜单能否正确合成 | 输入只送到获准的 Linux 会话 |
| 从远端操作 Mac 桌面 | 用户授权的 Mac 显示器 | 单独授权 Mac 键鼠控制 |

当前[每个应用有独立的 Xorg 和 Xpra 会话](../README.md#工作原理)。本地窗口继续由 Xpra 显示。抓取一个 Xorg 根窗口未必能还原 Mac 上看到的全部窗口，也不能代表所有 hl 应用。只共享一个应用时，窗口关闭或来源失效就停止共享，不能自动扩大到整块屏幕。

## 通用 Portal 放在 linux-app-on-hl

沿用[现有会话总线](../portal/session.mjs)、[Linux 端 D-Bus 服务](../portal/guest.py)和 [Mac 端入口](../portal/host.py)。现在已有文件选择和打开网页等接口，仍需实现屏幕流和远程输入。Linux 应用只需认识标准接口，无需了解 macOS 的采集方式。

```text
Mac 窗口或显示器 → ScreenCaptureKit → PipeWire → 会议应用或 CRD
获准的 hl 应用窗口 → 会话内画面采集 → PipeWire → 会议应用或 CRD

远程键鼠 → CRD → RemoteDesktop / EIS → 获准的 Linux 会话或 Mac 桌面
```

- **画面**　应用通过 [ScreenCast](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) 请求来源，Mac 端通过 [ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos) 采集所选内容。Linux 端发布 PipeWire 节点，向调用者返回受限连接。先验证像素格式、缩放、鼠标位置和帧率协商，再测每帧复制次数。现有 [JSON 通道](../portal/channel.py) 只适合控制消息，帧数据另走共享缓冲区。
- **输入**　需要控制时由 [RemoteDesktop](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html) 管理同一会话，通过 `ConnectToEIS` 接收 libei 事件。按共享区域映射坐标，分别处理 Linux 输入和 Mac 辅助功能授权。剪贴板和系统音频另行授权。撤销授权、调用者退出或会话断开时停止采集和输入，释放缓冲区及连接。
- **适用范围**　先确认客户端实际调用 Portal。仅通过 X11 自行截屏的应用不会自动获得 Mac 画面。采集层可以控制来源、分辨率和出帧节奏，远端编码、码率与网络传输仍由 CRD 的媒体进程决定。

## CRD 如何接入

[crd-for-linux](https://github.com/hanger-source/crd-for-linux#how-it-works) 给 Google 官方 Host 提供私有 D-Bus 和适用于 Wayland 的 Portal。可以借用它启动和注册 Host 的思路，让 Host 使用 hl 的通用 Portal。先确认在当前 Xorg 环境下 Host 确实选择了 Portal，并避免两个实现争用同一总线名称。CRD 应有自己的会话生命周期，退出某个会议应用不应导致整台远程设备离线。

希望已配对设备重连时减少重复输入。Google 账户、CRD 的 PIN 或配对、macOS 的录屏和控制权限、系统锁屏解锁各自独立。连接已运行的 Linux 应用不需要走 macOS 屏幕共享服务。Mac 锁屏、睡眠或重启后是否可用仍需分别验证。

### 官方 x86_64 进程与自编译 ARM64 进程能否协作

[Chromium 团队说明](https://groups.google.com/a/chromium.org/g/chromium-dev/c/yeeKrgR243o/m/uM3YZLXVAAAJ)指出，官方设备目录与信令服务使用非公开接口。单独编译出 ARM64 Host 无法保证它能注册到 Google。拟保留官方注册工具和认证流程，利用 [CRD 的 Linux 四进程设计](https://chromium.googlesource.com/chromium/src/+/main/remoting/docs/architecture.md) 尝试以下分工。

| 角色 | 候选运行方式 | 职责 |
| --- | --- | --- |
| `daemon` | 官方 x86_64，经 Rosetta | 启动进程、管理会话、协调 Mojo 进程间通信 |
| `network` | 官方 x86_64，经 Rosetta | 设备心跳、Google 信令、认证与会话协商 |
| `desktop` | 自编译 Linux ARM64 | 接入 Portal、取得画面和音频、传递输入 |
| `peer_connection` | 自编译 Linux ARM64 | 音视频编解码、WebRTC 传输及数据通道 |

**能否混用两种架构仍是关键未知项。** 核对过的 [Google Debian 仓库](https://dl.google.com/linux/chrome-remote-desktop/deb/dists/stable/Release) 仅列出 amd64。其 `159.0.8154.7` 软件包有 `chrome-remote-desktop-host --type=daemon` 服务入口和 `libremoting_core.so`。各角色通过同一程序选择，包中没有可单独替换的媒体程序。上游文档也说明多数 Linux 安装仍默认使用单进程。进程职责分开并不保证官方程序支持启动其他构建的子进程。

## 哪些结果会决定后续方向

1. **先独立跑通共享。** 用真实 Linux 客户端选一个 Mac 窗口，核对连续画面、调整大小、取消和停止。再验证远程输入只作用于所选对象。即使 CRD 混合运行受阻，这部分也能独立使用。
2. **尽早验证进程边界。** 在隔离环境确认目标版本能否启用四进程、能否按角色启动同版本 ARM64 构建，以及 Mojo 消息、文件描述符和共享内存能否跨架构传递。以官方客户端完成认证、出现首帧、交互并重连为准。若官方启动方式不支持这种组合，记录具体限制，再决定是否继续投入编码优化。
3. **把沙箱缺口单独交给 hl。** [上游隔离要求](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/remoting/SECURITY.md)涉及独立用户、Landlock 和 seccomp。结合[当前运行限制](../SECURITY.md#运行时)，按实际启动失败和权限检查结果确定要补的能力。正式接入前验证越权操作会被拒绝，不能仅凭进程启动成功判断隔离生效。
4. **在相同画质下判断收益。** 固定内容、分辨率、目标帧率和网络条件，对照官方 x86_64 与混合版本的整套进程 CPU、接收端实际帧率、输入到显示的延迟和带宽。ARM64 原生执行不保证硬件编码。如果编码仍占主要开销，再评估接入 macOS VideoToolbox。
