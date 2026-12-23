# 构建与贡献

日常安装请使用 [Release 安装器](https://github.com/hanger-source/linux-app-on-hl/releases)。以下命令用于构建和验证项目。构建脚本只生成本地文件，不调用 GitHub 发布接口。

## 版本和代码归属

| 变更 | 仓库和分支 |
| --- | --- |
| Linux ELF、系统调用、文件与套接字语义 | [hyper-linux 的 linux-app-on-hl 分支](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) |
| 通用窗口、尺寸、焦点、浮层和剪贴板 | [xpra 的 linux-app-on-hl 分支](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) |
| 在线安装、共享运行库、Mac 入口 | 本仓库的 `main` |
| 应用适配、支持的包、启动流程和默认名称 | 对应 Release 的独立 `*-profile.tar.gz` 附件 |

[versions.json](versions.json) 记录上游基线、两个 Fork 的准确提交及供应商包。每个 Fork 可独立合入上游变更和维护本地修复。主仓库只在重新验收后更新引用。版本变化要重新构建发布附件，避免替换同一 URL 下的文件。

## 构建

使用 Apple Silicon 和 macOS 27.2 或更新版本。需要 Xcode 命令行工具、Git、含开发头文件的 Python 3.14 和 LLVM 的 `ld.lld`。若已有 Homebrew，可以运行 `brew install python@3.14 lld`。构建端不需要微信安装包、登录数据、预制的 Linux 镜像或正在运行的 Linux 系统。

先从目标 [Release](https://github.com/hanger-source/linux-app-on-hl/releases) 下载需要的适配包，用 `SHA256SUMS` 校验后解压到独立目录。下面假设已解压到 `~/Downloads/app-profile/`，目录根部有 `profile.json`。

```sh
git clone https://github.com/hanger-source/linux-app-on-hl.git
git clone -b linux-app-on-hl https://github.com/hanger-source/hyper-linux.git
git clone -b linux-app-on-hl https://github.com/hanger-source/xpra.git
cd linux-app-on-hl
python3.14 -B build/release.py --hl ../hyper-linux --xpra ../xpra \
  --profile "$HOME/Downloads/app-profile" --output dist/local --cache downloads
```

构建器用 `git archive` 读取固定提交，不带入工作树的未提交内容。它在临时目录生成 hl、Xorg dummy 驱动、Debian 运行库、窗口组件、离屏检查程序和 CLI 安装器。Mac Xpra 的原始签名包仅用于链接，用户安装时从供应商下载。不要把个人 `.deb`、完整 `.app`、运行目录、日志或凭据提交到 Git。

`--output` 需要新目录。省略 `--cache` 会在私有临时目录获取依赖。显式提供缓存目录时，仅复用与清单完全匹配的文件。确认不再需要后，可将该缓存目录移到废纸篓。重新构建的一组附件应一起使用，安装器按本次运行包摘要定位组件。

## 适配包

每个受支持的安装包传一次 `--profile`。构建读取下列外部输入，按 `files` 明确列出的文本文件生成独立附件。不要把应用适配目录提交到 Git。

| 字段 | 用途 |
| --- | --- |
| `id` | 稳定的应用标识，决定 Bundle ID、安装记录和私有数据目录，升级时沿用 |
| `sha256`、`package`、`architecture`、`version` | 本地包匹配和 Debian control 字段校验，目前要求 ARM64 和 xz 压缩 |
| `defaultName`、`defaultExecutable`、`macVersion`、`macBuild` | 首装名称默认值和 macOS 版本字段 |
| `programDir`、`icon`、`binaries` | deb 中的程序目录、PNG 图标路径，以及相对于程序目录的可执行文件列表 |
| `files` | 适配包内的相对路径列表，包含 `session.mjs`、`macos/xpra-renderer.py` 及所需脚本和配置 |

入口和脚本间的通信见 [macos/windows.m](macos/windows.m)。适配脚本通过 `LAOH_RUNTIME`、`LAOH_PROFILE`、`LAOH_DATA_ROOT` 和 `LAOH_APP_NAME` 获取当前环境。程序位于适配目录旁的 `program/`。适配脚本以当前用户身份执行，构建前请审阅全部内容。

## 本地验收

使用自己从官方取得的受支持微信包。运行下面的检查会在临时目录安装、改名、复用运行环境和测试拒绝覆盖。不会登录，也不会在桌面上操作微信。未发布的构建使用本地运行包，供应商文件仍按固定地址和摘要获取。

```sh
./tests/verify-install.zsh dist/local ~/Downloads/WeChatLinux_arm64.deb
```

已安装的应用也可以独立执行离屏检查。自定义过名称时，替换对应路径。

```sh
"$HOME/Applications/Linux 微信.app/Contents/MacOS/WeChat" --check-display
```

检查通过时，应用菜单名称、Xpra 两端版本、Fcitx5 拼音和微信动态库解析应正常，MIT-SHM 两帧都应输出 `0 mismatches`，退出码为 0。该入口使用独立会话和临时数据，关闭剪贴板，不启动微信。真实登录、聊天、输入、图片复制、跨显示器和导入仍需独立验证。

## 更新和发布

- 更新软件包时，从 Debian 的已签名 InRelease 核对对应 Packages、Sources 索引。更新 [packages.sha256](build/packages.sha256) 和 [sources.sha256](build/sources.sha256)，保持二进制包的 Source 字段与源包版本一致。构建器按这两份清单验证下载。
- 更新 Xpra 时，同时核对官方 macOS 和 Linux 发行包、Python ABI、上游基线及 Fork 的差异。构建器提取本分支修改的 Python 文件，遇到新增、删除、重命名或二进制变动时会停止，需检查新的打包方式。
- 新软件包需要独立适配和真实验证。安装器只接受构建时收录的安装包摘要，下载后校验对应适配包的摘要。仅更新适配包不会改变共享运行库的标识。
- 对外分发时在上述构建命令中加 `--sources`，同时提供生成的两个源码附件、主项目源码和 `SHA256SUMS`。核对 [第三方许可](THIRD_PARTY.md) 和 [安全说明](SECURITY.md)。日常安装不会下载这些源码附件。

提交问题时请说明系统、显示器倍率、版本和最短复现步骤。不要提交聊天截图、二维码、原始崩溃转储或个人数据。涉及尺寸问题时，请区分 Mac 逻辑点、Linux 像素、客户区和外框。
