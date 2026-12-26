# Linux App on HL

[English](README.en.md) · [下载与版本说明](https://github.com/hanger-source/linux-app-on-hl/releases/latest) · [构建与适配](CONTRIBUTING.md) · [安全说明](SECURITY.md)

在 Apple Silicon Mac 上运行 Linux ARM64 桌面应用。**hyper-linux** 执行 Linux 程序，**Xpra** 把各个窗口显示在 macOS 桌面上。安装器把受支持的 `.deb` 制作成 `.app`，可以从 Finder 或 Dock 启动，无需启动完整的 Linux 虚拟机。

应用各自拥有独立的进程、显示会话和数据目录。使用同一版本运行环境的应用共用一份 hl、Xorg、Xpra、输入法和基础库。

支持图形加速的适配包可用 Mesa Venus 和 MoltenVK 将 Vulkan 命令交给 Apple GPU。Xpra 通过共享内存传送窗口画面，Mac 客户端可用 Metal 显示。部分应用仍要把像素读回内存，CPU 占用取决于实际内容。

## 安装

需要 Apple Silicon、macOS 27.2 或更新版本、网络连接和约 5 GiB 可用空间。安装时无需 Homebrew、XQuartz、编译工具或管理员权限。

1. 从应用官方渠道获取 **ARM64 deb**。在 [v0.2.10 发布页](https://github.com/hanger-source/linux-app-on-hl/releases/tag/v0.2.10)查看支持范围和已知限制。适配包以原始 deb 的 SHA-256 命名，安装器会自动匹配。
2. 下载同一发布页的 [macOS ARM64 安装器](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.2.10/linux-app-on-hl-0.2.10-macos-arm64.zip)，按 [SHA256SUMS](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.2.10/SHA256SUMS) 的 ZIP 条目核对后解压。运行组件和适配包会自动下载。
3. 用普通用户打开终端，执行以下命令。将示例中的 `app_arm64.deb` 换成实际文件名，也可以把文件拖入终端填入路径。

```sh
cd ~/Downloads/linux-app-on-hl-0.2.10-macos-arm64
./install.zsh ~/Downloads/app_arm64.deb
```

首次安装约下载 345 MiB。安装器核对文件、组装共享环境、提取应用并离屏检查显示、输入法和动态库。完成后在 Finder 的 **前往 → 个人 → 应用程序** 中打开生成的应用，之后可移走安装器和原始 `.deb`。

项目使用本地签名，尚未获得 Apple 公证。应用可以联网并与 Mac 交换剪贴板内容。请只安装可信软件，先了解[运行时的安全限制](SECURITY.md)。

## 升级

使用支持 `--upgrade` 的新版安装器。退出应用，在解压后的目录中按应用标识升级。例如，微信改名为 Relay 后仍使用 `wechat`。

```sh
./install.zsh --upgrade wechat
```

只要新版仍支持已装的微信版本，就无需原始 `.deb`。要更换微信本体，按首次安装的方式传入新的 `.deb`。两种方式都沿用原名称、进程名、图标和用户数据。

新版安装器可直接升级已装的正式版 v0.2.10。它按安装记录复用未变的程序、适配包和依赖，只下载并校验新增或变更的部分。版本和选项均未变化时直接结束。新版本在独立目录组装，成功后再替换原应用。

## 自定义应用

```sh
./install.zsh ~/Downloads/app_arm64.deb \
  --name "工作台" --process-name Workbench --icon ~/Pictures/app.png
```

| 参数 | 作用 |
| --- | --- |
| `--name` | 指定应用文件名、Finder 和菜单显示名、应用主窗口名称，以及子进程的名称前缀。无需加 `.app` |
| `--process-name` | 指定 macOS 入口可执行文件和主进程名 |
| `--icon` | 使用本地 `.icns` 或正方形 `.png` 文件 |

系统窗口预览会用自定义名称代替程序的默认标题。文档、网页和对话框的独立标题会保留。

按 `⌘M` 或选择「窗口 → 最小化」可将当前窗口缩到 Dock。使用自绘标题栏的应用也可以这样操作。

上例的 Mac 主进程是 `Workbench`。Linux 应用及其派生进程共用 `工作台-app`，可通过 PID 区分。独立启动的组件分别使用 `工作台-Xorg`、`工作台-Xpra`、`工作台-node` 等名称。

macOS 短进程名最多 16 字节，安装器会缩短过长的前缀。部分工具还会显示 hl 添加的架构后缀，例如 `(aarch64-linux)`。

首次安装时，默认名称来自适配包，图标来自应用安装包。要改名、换图标或升级，请先退出应用，再运行安装器。省略的选项沿用已保存的名称和现有图标。安装器按应用标识管理安装记录，改名不会创建第二份数据。

## 鼠标和字体

箭头、文本选择、链接和调整窗口大小等常用指针跟随 macOS 的指针大小。应用自绘的光标和隐藏光标保持原样。

支持系统字体的应用可以使用本机的苹方和系统西文字体。内置网页可以按页面指定的字体显示，包括 Noto。运行环境只读挂载当前用户的字体缓存，安装包不含 Apple 字体。

## 使用 Mac 输入法

接入输入法桥接的应用跟随 Mac 当前输入法。用系统快捷键切换中英文，在输入框内输入拼音，按空格选词，按 Esc 取消。

输入法桥接只处理报告了焦点的输入框。应用标记为密码、敏感或禁用输入法的字段会跳过桥接。部分内嵌网页和小程序的编辑器可能不提供光标位置。

## 使用摄像头、麦克风和扬声器

启用原生音视频的适配包使用 Mac 默认音频设备。每次开始视频采集时，应用会选择当时的默认摄像头。启用这项功能需要运行环境和适配包同时支持。

启动音视频服务、列出设备和播放声音都不需要打开输入设备。Linux 应用请求视频流或开始录音时，macOS 可能会以已安装应用的名称询问权限。可以在“系统设置 → 隐私与安全性”中的“摄像头”和“麦克风”分别管理。

## 用 Mac 默认浏览器打开链接

接入桌面接口的应用可以通过“在默认浏览器中打开”把 HTTP 和 HTTPS 链接交给 Mac。应用自行显示的内置网页和小程序仍在应用里运行。浏览器使用 Mac 上自己的登录状态和历史记录。v0.2.2 及更早的运行环境不包含这个接口。

## 在 Mac 上接收通知

带有通知组件的运行环境会将 Linux 桌面通知送到 macOS 通知中心。首次发送时，按系统提示允许已安装的应用发送通知。之后可在“系统设置 → 通知”中按应用调整横幅、声音和预览。v0.2.9 及更早的运行环境未包含此组件。

通知使用安装时选定的应用图标。点击通知或操作按钮会将操作交回仍在运行的 Linux 应用，能否跳转到具体内容取决于应用提供的操作。应用自己绘制的浮窗不会自动转成系统通知。

部分应用只请求用户查看窗口。适配包可以为这种信号提供固定的提示文字，点击后回到对应窗口。窗口持续请求关注期间只提醒一次。

## 使用 Mac 文件面板

启用[文件接口](portal)的应用可以调用 macOS 的打开和保存面板，也可以让 Finder 显示文件位置。实际可用的入口取决于适配包和应用调用的 Linux 接口。应用自绘的文件浏览器仍保留原界面。

| 在面板中选择 | 本次会话内的权限 |
| --- | --- |
| 打开一个或多个文件 | 只读所选文件，同目录的其他文件不会一起开放 |
| 保存文件 | 允许创建或改写指定文件 |
| 选择文件夹并允许读写 | 允许读写其中的文件和子目录，包括删除内容 |

操作直接作用于原文件。退出应用后，临时路径失效。再次打开应用时可能需要重新选择。应用已保存到自身数据目录的副本会保留。

## 工作原理

```mermaid
flowchart TB
    subgraph linux["Linux 进程 · hl"]
        direction LR
        I["Fcitx5"] <-->|D-Bus / XIM| W["Linux 应用"]
        W -->|X11| X["Xorg dummy"]
        X --> S["Xpra 服务端"]
        W -->|D-Bus| F["文件选择、定位和网页链接"]
    end
    subgraph mac["macOS"]
        direction LR
        M["Xpra Mac 客户端"] --> A["原生窗口和菜单"]
        M --> P["文件面板、Finder 和默认浏览器"]
    end
    linux <-->|本地 Unix 套接字| mac
```

[hyper-linux](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) 使用 Hypervisor.framework 执行 Linux ELF 并转换系统调用。应用通过 X11 连接 Xorg dummy。Linux 侧的 [Xpra](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) 服务端通过本地 Unix 套接字把窗口交给 Mac 客户端。应用的 macOS 入口负责菜单和 Dock 图标。

| 组件 | 职责 |
| --- | --- |
| [安装器](installer) | 在本机匹配软件包，校验并安装运行组件和适配包，生成和更新 `.app` |
| [共享运行环境](versions.json) | 按版本固定两个 Fork 的提交及配套依赖。更新分支不会改变已安装的应用 |
| [桌面接口](portal) | 转发桌面通知和操作，使用默认浏览器打开网页，提供按应用和会话隔离的文件访问 |
| [应用适配包](https://github.com/hanger-source/linux-app-on-hl/releases) | 每个受支持的软件包对应一个 `*-profile.tar.gz`，包含安装元信息、默认名称、路径和会话脚本，仅随 Release 分发 |

应用本体由用户提供。安装器从 GitHub Releases 获取项目构建的组件，从 Node.js、Xpra、Debian 和清华大学开源软件镜像站获取缺少的依赖，校验下载后在本机组装。新增适配和本地构建见[贡献指南](CONTRIBUTING.md)。

## 文件位置与卸载

| 位置 | 内容 |
| --- | --- |
| `~/Applications/<应用名>.app` | macOS 入口、Linux 应用程序、图标和适配包 |
| `~/Library/Application Support/Linux App on HL/Runtimes/<运行版本>/` | 共享的程序文件和依赖 |
| `~/Library/Application Support/Linux App on HL/Apps/<应用标识>/` | 应用专用数据，具体布局由适配包决定 |

在同一磁盘上可以把应用移到 `/Applications`。请保留文件名，安装器在有写权限时可原地更新。换用户或换 Mac 时需重新安装，单独复制 `.app` 不会带走共享环境和数据。

要卸载，请先退出应用，再把 `.app` 移入废纸篓。用户数据会保留。可在安装器目录单独运行 `./install.zsh --prune`，将已无引用且空闲的运行版本移入废纸篓。

## 许可

本仓库自有代码采用 [Apache-2.0](LICENSE)。Xpra 及其他组件沿用各自的许可。用户提供的应用、图标和商标不在本项目授权范围内。详见[第三方组件](THIRD_PARTY.md)。
