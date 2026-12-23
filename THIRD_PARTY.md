# 第三方组件与授权

[Apache-2.0](LICENSE) 覆盖本仓库的原创代码。第三方组件按各自许可提供，原有声明和源码获取义务继续适用。本项目独立维护，与应用提供方及上游组件维护者没有官方合作关系。

| 组件 | 来源和用途 | 许可和源码 |
| --- | --- | --- |
| hyper-linux | 从 [维护分支](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) 取源码，打包时接入本项目的 [macOS 进程命名代码](macos/hl) | [Apache-2.0](https://github.com/hanger-source/hyper-linux/blob/linux-app-on-hl/LICENSE)，保留上游版权与修改说明 |
| Xpra 7.0.3 | 安装时从 xpra.org 获取 Mac pkg 和 Linux deb，将 [Fork](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) 的修改版 Python 源文件装入匹配位置 | [GPL-2.0-or-later](https://github.com/hanger-source/xpra/blob/linux-app-on-hl/COPYING)，相关文件保留原有声明。与其结合的分发必须继续满足适用的 GPL 条件 |
| Xorg dummy | Debian 的 xf86-video-dummy 0.4.0，应用来自 Xpra 的 Constant DPI 和 Disconnect 补丁 | 见驱动源码中的 COPYING 和 [Xpra 打包目录](https://github.com/hanger-source/xpra/tree/linux-app-on-hl/packaging/debian/xserver-xorg-video-dummy) |
| Debian Bookworm ARM64 | Xorg、glibc、Python、Fcitx5、libime、字体和其他运行库 | 各软件包的版权信息位于运行环境的 `root/usr/share/doc/<包名>/copyright`，通用许可文本在 `root/usr/share/common-licenses/` |
| Node.js | 从 [nodejs.org](https://nodejs.org/en/download/archive/v22.22.3) 下载官方 Darwin ARM64 发行包 | 随发行包的 LICENSE 安装在运行环境的 `licenses/node.txt`，包含相关第三方声明 |
| 用户提供的 Linux 应用 | 从应用官方渠道取得，在本机提取 | 应用及其图标由各自权利人授权。本项目不分发应用本体或图标，也不授予商标使用权 |

## 获取对应源码

- [主仓库](https://github.com/hanger-source/linux-app-on-hl/releases)的版本标签提供安装器、原生入口、窗口宿主和构建脚本。每个 `*-profile.tar.gz` 附件单独提供应用适配的脚本和配置，按原许可分发。
- [versions.json](versions.json) 中的两个 commit 固定 hl 和 Xpra 的源码。构建本版 hl 还需要同一主仓库标签下的[命名模块和补丁](macos/hl)。`runtime-*.tar.xz` 提供编译好的 hl、窗口宿主、dummy 驱动和离屏检查程序，同时包含修改过的 Xpra Python 源文件、配置和许可声明。
- [构建与运行输入清单](build/packages.sha256) 给出 dummy 驱动原始源码和各 Debian 软件包的下载地址及 SHA-256。驱动补丁来自固定的 Xpra 提交。构建命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 安装器直接从 Debian 获取运行依赖。可按 [Debian 源包清单](build/sources.sha256) 自行下载对应的 `.dsc`、原始源码和补丁。若再分发装好的运行环境，请参阅 [Debian 分发说明](https://www.debian.org/CD/vendors/legal) 并满足各组件许可要求。

## English summary

The Apache-2.0 grant applies to original code in this repository. Xpra retains GPL-2.0-or-later terms. Respect the relevant GPL conditions when distributing combined work. The release includes the modified Xpra Python sources and application profile scripts. See the pinned commits in [versions.json](versions.json), the [driver and package inputs](build/packages.sha256) and the [Debian source index](build/sources.sha256). The installer fetches original Node, Xpra and Debian packages directly from their publishers. Users supply applications under their respective licenses. This project does not distribute those applications or their icons, or grant trademark rights.
