# Linux App on HL

[English](README.en.md) · [下载](https://github.com/hanger-source/linux-app-on-hl/releases) · [构建与贡献](CONTRIBUTING.md) · [安全边界](SECURITY.md)

在 Apple Silicon Mac 上运行已适配的 Linux ARM64 桌面应用。安装器把你提供的 Linux 软件包制作为可从 Finder 和 Dock 启动的 `.app`。多个应用可以复用同一版本的运行库，各自拥有独立的进程、窗口会话和数据目录。

**第一版只支持 Linux 微信 4.1.13.29 ARM64。** 这是社区项目，与腾讯无隶属关系。微信本体由你从[微信官网](https://linux.weixin.qq.com/)取得。无需安装 Linux 发行版、XQuartz、Homebrew 或编译工具。

## 安装

需要 Apple Silicon、macOS 27.2 或更新版本和网络连接。开发时使用 macOS 27.2.1。请用普通用户在原生终端运行，给下载、解包和应用留出约 5 GiB 空间。

1. 下载 [macOS ARM64 安装器](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.1.0/linux-app-on-hl-0.1.0-macos-arm64.zip)，按 [SHA256SUMS](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.1.0/SHA256SUMS) 中的 ZIP 条目核对文件，再解压。其余组件由安装器自动获取。
2. 在微信官网选择 **ARM 版 → deb**。安装器在本机按文件的 SHA-256 匹配支持列表，再下载同一 Release 的独立适配包。官网换包后，只有经过验证的版本才能安装。
3. 在终端中进入解压后的目录，运行以下命令。也可以把下载的 `.deb` 文件拖进终端填入路径。

```sh
cd ~/Downloads/linux-app-on-hl-0.1.0-macos-arm64
./install.zsh ~/Downloads/WeChatLinux_arm64.deb
```

首次安装约下载 345 MiB。安装器从 GitHub Releases 获取本项目的运行组件和适配包，从 nodejs.org、xpra.org、deb.debian.org 和 security.debian.org 直接下载固定版本的依赖。安装器显示进度，逐包校验后在本机组装共享环境、提取微信和图标、签名并离屏检查显示、拼音和动态库。

安装器不会上传安装包、登录或读取现有聊天数据。完成后，从 Finder 的 **前往 → 个人 → 应用程序** 打开刚生成的应用，自行确认登录。之后可移走原始 `.deb` 和安装器。可执行组件使用本地签名，项目尚未取得 Developer ID 签名或 Apple 公证。受管理的 Mac 可能限制运行，请遵守设备策略。

## 自定义名称和图标

```sh
./install.zsh ~/Downloads/WeChatLinux_arm64.deb \
  --name "工作微信" --process-name WorkChat --icon ~/Pictures/chat.png
```

| 选项 | 作用 |
| --- | --- |
| `--name` | 应用文件名、Finder 名称和应用菜单，默认 `Linux 微信` |
| `--process-name` | Mac 入口可执行文件及主进程名，默认 `WeChat`。Linux 子进程、hl 和 Node 各自保留原名 |
| `--icon` | 本地 `.icns` 或正方形 `.png`。首次安装默认从用户的微信包提取 |
| `--prune` | 单独运行 `./install.zsh --prune`，把已无引用且空闲的旧运行版本移到废纸篓 |

同一用户只有一份受管理的微信安装。改名、换图标和升级共用固定的应用标识和数据目录。先退出微信，再用对应版本安装器安装，未指定的名称和图标会保留。同名的其他应用会阻止安装，选用其他名称即可。

## 使用范围

- 支持独立 Mac 窗口、Dock 恢复、中文拼音、宿主时区，以及文字和图片的双向剪贴板。单按左 Shift 切换中英文。
- 小程序和链接暂时打不开。连接或切换显示器后，窗口可能偏离预期位置。部分浮层会出现绘制不完整。
- 当前关闭文件转发、宿主 URL 打开、摄像头、麦克风等 Xpra 通道。未验证其他 Linux 应用、Intel Mac 或其他微信版本。
- 微信辅助进程当前需要 `--no-sandbox`，Xpra 解析线程的 seccomp 过滤器在 hl 中无法生效。应用仍可联网并交换剪贴板内容。请先阅读[安全说明](SECURITY.md)，仅使用可信的软件包。

### 首次登录后无法从手机导入聊天记录

如果在电脑端点「从手机导入」时提示「你的手机暂不支持以这种方式导入聊天记录到电脑端」，请先确认没有正在进行的导入或传输，再从应用菜单退出微信。重新打开并登录后，再试一次「从手机导入」。在一次实测中，这样就恢复了导入，未重装或清空数据。

## 程序和数据在哪里

| 位置 | 用途 |
| --- | --- |
| `~/Applications/<应用名>.app` | Mac 入口、微信二进制、图标和应用专用配置 |
| `~/Library/Application Support/Linux App on HL/Runtimes/<版本>` | 共享的 hl、Xorg、Xpra、输入法、Node 和 Linux 运行库 |
| `~/Library/Application Support/Linux App on HL/Apps/wechat/` | 微信用户目录、聊天数据、设备标识和拼音词频 |
| `~/Library/Logs/Linux App on HL/wechat/last-failure.json` | 最近一次异常退出的诊断摘要 |

微信看到的 `/home/user` 对应 Mac 上的 `~/Library/Application Support/Linux App on HL/Apps/wechat/home/`。目录由适配包的固定标识决定。当前安装器不提供自定义数据位置的参数。改名不会迁移数据，也不会创建第二份账号环境。

应用默认装在 `~/Applications`，可以在同一磁盘上移到 `/Applications`。请保留原文件名，安装器会在有写权限时原地更新。共享环境和数据仍属于安装时的 macOS 用户。换用户或换 Mac 时请重新安装，单独拷贝 `.app` 无法带走运行库或聊天记录。卸载时退出应用，把 `.app` 移入废纸篓。安装器保留用户数据，也会保留仍被旧应用引用的运行库。

## 工作原理

```mermaid
flowchart TB
    subgraph linux["Linux 进程 · hl"]
        direction LR
        I["Fcitx5 拼音"] -->|D-Bus| W["Linux 应用"]
        W -->|X11| X["Xorg dummy"]
        X --> S["Xpra 服务端"]
    end
    subgraph mac["macOS"]
        direction LR
        M["Xpra Mac 客户端"] --> A["原生窗口和菜单"]
    end
    linux <-->|本地 Unix 套接字| mac
```

[hyper-linux 分支](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) 使用 Hypervisor.framework 在进程级执行 Linux ELF 并转换系统调用，无需启动完整 Linux 客户机。[Xpra 分支](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) 维护窗口、缩放、焦点和剪贴板适配。本仓库提供通用安装器、Mac 入口和共享运行库的构建脚本。

各应用的适配只随 [Release](https://github.com/hanger-source/linux-app-on-hl/releases) 单独分发为 `*-profile.tar.gz`。其中包含版本信息、路径、默认名称和可审阅的启动脚本。CLI 只记录下载地址和校验信息。安装后所需文件随应用保存。

[版本清单](versions.json) 固定两个 Fork 的提交和配套包。Fork 可以各自同步上游、修复问题，经过验证的新组合才会进入下一次发布。已安装应用不跟随分支自动变化。

主项目自有代码使用 [Apache-2.0](LICENSE)。Xpra 的 GPL 要求和其他组件的许可继续适用。微信、商标及图标不在本项目授权范围内。详见[第三方组件](THIRD_PARTY.md)。
