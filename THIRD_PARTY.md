# 第三方组件与授权

[Apache-2.0](LICENSE) 覆盖本仓库的原创代码。第三方组件按各自许可提供，原有声明和源码获取义务继续适用。本项目与腾讯、Apple、Debian、Node.js、Xpra 及 hyper-linux 的上游维护者没有官方合作关系。

| 组件 | 来源和用途 | 许可和源码 |
| --- | --- | --- |
| hyper-linux | 从 [维护分支](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) 构建 hl | [Apache-2.0](https://github.com/hanger-source/hyper-linux/blob/linux-app-on-hl/LICENSE)，保留上游版权与修改说明 |
| Xpra 7.0.3 | 安装时从 xpra.org 获取 Mac pkg 和 Linux deb，将 [Fork](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) 的修改版 Python 源文件装入匹配位置 | [GPL-2.0-or-later](https://github.com/hanger-source/xpra/blob/linux-app-on-hl/COPYING)，相关文件保留原有声明。与其结合的分发必须继续满足适用的 GPL 条件 |
| Xorg dummy | Debian 的 xf86-video-dummy 0.4.0，应用来自 Xpra 的 Constant DPI 和 Disconnect 补丁 | 见驱动源码中的 COPYING 和 [Xpra 打包目录](https://github.com/hanger-source/xpra/tree/linux-app-on-hl/packaging/debian/xserver-xorg-video-dummy) |
| Debian Bookworm ARM64 | Xorg、glibc、Python、Fcitx5、libime、字体和其他运行库 | 各软件包的版权信息位于运行环境的 `root/usr/share/doc/<包名>/copyright`，通用许可文本在 `root/usr/share/common-licenses/` |
| Node.js | 从 [nodejs.org](https://nodejs.org/en/download/archive/v22.22.3) 下载官方 Darwin ARM64 发行包 | 随发行包的 LICENSE 安装在运行环境的 `licenses/node.txt`，包含相关第三方声明 |
| Linux 微信 | 用户从[官网](https://linux.weixin.qq.com/)取得，本机提取 | 专有软件。本仓库、安装器和运行库附件不分发微信本体、商标或图标，使用须遵守软件提供方条款 |

## 获取对应源码

每个公开版本的 [GitHub Release](https://github.com/hanger-source/linux-app-on-hl/releases) 同时提供以下材料，普通安装不需要下载源码。

- 主仓库对应版本的 Source code 包含安装器、原生入口、窗口宿主和构建脚本。
- `*-profile.tar.gz` 附件单独提供应用适配的脚本源码与配置，不含应用程序或图标。自有代码使用 Apache-2.0，与 Xpra 结合的分发仍需遵守相应的 GPL 条件。
- `components-<version>-sources.tar.gz` 包含两个 Fork 的对应 Git 源码归档、版本清单和 dummy 驱动原始源码。驱动补丁在其中的 Xpra 归档内。代码与构建命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- `debian-<version>-sources.tar` 包含 Debian 运行库对应的 `.dsc`、上游源码、Debian 补丁和随附签名文件。每个源包在同一目录中，可用 Debian 的 `dpkg-source -x <包名>.dsc` 解开。参见 [Debian 分发说明](https://www.debian.org/CD/vendors/legal)。
- [二进制输入](build/packages.sha256)、[Debian 源包](build/sources.sha256) 和 [Fork 提交](versions.json) 均按版本固定。Release 的 `SHA256SUMS` 用于核对附件。

## English summary

The Apache-2.0 grant applies to original code in this repository. Xpra retains GPL-2.0-or-later terms. Respect the relevant GPL conditions when distributing combined work. The same release provides the project source, both fork snapshots, the original dummy driver source, the patches and corresponding Debian source packages. Node and the original Xpra packages come directly from their publishers. Users supply WeChat under its own terms. No WeChat binaries, icons or trademark rights are distributed here.
