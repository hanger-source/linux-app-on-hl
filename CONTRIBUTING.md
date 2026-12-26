# 构建与贡献

日常安装请使用 [Release 安装器](https://github.com/hanger-source/linux-app-on-hl/releases)。以下命令用于构建和验证项目。构建脚本只生成本地文件，不调用 GitHub 发布接口。

## 版本和代码归属

| 变更 | 仓库和分支 |
| --- | --- |
| Linux ELF、系统调用、文件与套接字语义 | [hyper-linux 的 linux-app-on-hl 分支](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) |
| macOS 进程的命名 | 本仓库的[安装器](installer/install.mjs)负责生成启动入口，适配包负责按角色启动 |
| 通用窗口、尺寸、焦点、浮层和剪贴板 | [xpra 的 linux-app-on-hl 分支](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) |
| 在线安装、共享运行库、Mac 入口、原生输入法、音视频、通知、文件选择、Finder 和默认浏览器 | 本仓库的 `main` |
| 应用适配、支持的包、启动流程和默认名称 | 对应 Release 的独立 `*-profile.tar.gz` 附件 |

[versions.json](versions.json) 记录上游基线、两个 Fork 的准确提交及供应商包。每个 Fork 可独立合入上游变更和维护本地修复。主仓库只在重新验收后更新引用。版本变化要重新构建发布附件，避免替换同一 URL 下的文件。

## 构建

使用 Apple Silicon 和 macOS 27.2 或更新版本。需要 Xcode 命令行工具、Git、含开发头文件的 Python 3.14 和 LLVM 的 `ld.lld`。若已有 Homebrew，可以运行 `brew install python@3.14 lld`。构建不需要目标应用的安装包、用户数据、预制的 Linux 镜像或正在运行的 Linux 系统。

GPU 构建还需要 LLVM、pkg-config、libepoxy、MoltenVK 1.4.2、Ninja、glslang 和 Python 环境中的 Meson、Mako、PyYAML、packaging。按 [hl 的 Venus 构建说明](https://github.com/hanger-source/hyper-linux/blob/2f1c0a7880cee148b742a116244e2ee91cf0e472/tools/venus/README.md) 准备独立的 Debian 12 ARM64 开发 sysroot 和指定提交的源码。把 `ARM64_SYSROOT` 指向该目录，构建时会在其中安装协议头文件。将 `GPU_SOURCES` 指向含 `virglrenderer`、`mesa-upstream`、`venus-protocol` 和 `Vulkan-Headers` 的目录。Vulkan-Headers 使用 `6802bb4733b63ed5efd3adb308a6c885ef180ea1`。构建目录应是尚未创建的新目录。

先从目标 [Release](https://github.com/hanger-source/linux-app-on-hl/releases) 下载需要的适配包，用 `SHA256SUMS` 校验后解压到独立目录。下面假设已解压到 `~/Downloads/app-profile/`，目录根部有 `profile.json`。

```sh
git clone https://github.com/hanger-source/linux-app-on-hl.git
git clone -b linux-app-on-hl https://github.com/hanger-source/hyper-linux.git
git clone -b linux-app-on-hl https://github.com/hanger-source/xpra.git
cd linux-app-on-hl
work=$(mktemp -d -t laoh-graphics)
python3.14 -B build/graphics.py --hl ../hyper-linux --sources "$GPU_SOURCES" \
  --sysroot "$ARM64_SYSROOT" --output "$work/gpu"
python3.14 -B build/release.py --hl ../hyper-linux --xpra ../xpra \
  --graphics "$work/gpu" \
  --profile "$HOME/Downloads/app-profile" --output dist/local --cache downloads
```

`build/graphics.py` 生成 GPU 助手、Mesa 驱动、窗口显示库、Vulkan 层及 GLES 读回库。发布构建核对对应 hl 的源码，并从 Xpra 固定提交的 `packaging/linux-app-on-hl` 目录取出适配包引用的共享帧和窗口脚本。适配包内的同名文件必须与它们一致。适配包自身仍通过 Release 单独发布。MoltenVK 在用户安装时下载，libepoxy 随 Xpra 下载。

构建器用 `git archive` 读取两个 Fork 的固定提交，不带入它们工作树的未提交内容。它编译 hl、Xorg dummy 驱动、窗口组件、离屏检查程序和 Mac 入口，提取 Xpra 改动过的 Python 源文件。Debian 头文件、链接库和 Mac Xpra 的签名包用于构建。安装器按清单从上游下载运行依赖，在本机解包、转换 Linux 绝对链接并用 hl 生成 GLib 配置和 MIME 类型缓存。不要把个人 `.deb`、完整 `.app`、运行目录、日志或凭据提交到 Git。

`--output` 需要新目录。省略 `--cache` 会在私有临时目录获取依赖。显式提供缓存目录时，仅复用与清单完全匹配的文件。确认不再需要后，可将该缓存目录移到废纸篓。重新构建的一组附件应一起使用，安装器按本次运行包摘要定位组件。

### 增量升级

运行 `./install.zsh --upgrade wechat` 时，安装器从现有应用读取软件包标识，按内容摘要复用本机组件。两版依赖一致时直接克隆整组文件。依赖变化时，构建器随安装器提供的 `package-files.json` 决定每个未变的 Debian 和 Linux Xpra 包应保留哪些文件。安装器只获取缺少的包，并在新目录应用本次发布的覆盖文件。

安装记录自动保留下一次升级需要的摘要。正式版 v0.2.10 尚未记录依赖，`installer/0.2.10.json` 是从该次发布附件提取的一次性基准，只匹配对应的运行标识和归档摘要。后续发布无需维护历史版本清单。

## 适配包

每个受支持的安装包传一次 `--profile`。构建读取下列外部输入，按 `files` 明确列出的文本文件生成独立附件。不要把应用适配目录提交到 Git。

| 字段 | 用途 |
| --- | --- |
| `id` | 稳定的应用标识，决定 Bundle ID、安装记录和私有数据目录，升级时沿用 |
| `sha256`、`package`、`architecture`、`version` | 本地包匹配和 Debian control 字段校验，目前要求 ARM64 和 xz 压缩 |
| `defaultName`、`defaultExecutable`、`macVersion`、`macBuild` | 首装名称默认值和 macOS 版本字段 |
| `windowTitles` | 可选的原始窗口名数组，用于补充 Linux 程序在不同语言下的应用名，例如 `["文稿", "Writer"]` |
| `hostLibraries` | 可选的 Mac 动态库文件名数组。库放在适配目录的 `macos/` 下，不重复列入 `files`。构建时检查 ARM64 架构与签名，安装时移入应用的 `Contents/Frameworks` 并拒绝同名替换 |
| `programDir`、`icon`、`binaries` | deb 中的程序目录、PNG 图标路径，以及相对于程序目录的可执行文件列表 |
| `processRoles` | 独立启动的辅助组件名。精确名称 `GPU` 启用原生图形进程和图形库，`Xorg`、`Xpra` 等角色由 hl 启动。每个名称限 1 至 11 个 ASCII 字符，以字母或数字开头，可含 `._+-`，忽略大小写后须唯一。`app` 和 `node` 由安装器提供，不列入此字段 |
| `files` | 适配包内的相对路径列表，包含 `session.mjs`、`macos/xpra-renderer.py` 及所需脚本和配置 |
| `fileAccess` | 可选的文件操作列表，按需选用 `open`、`save`、`directory`、`reveal`，省略或空数组表示关闭 |
| `nativeMedia` | 启用原生音视频。默认关闭。启用时在 `processRoles` 中声明 `Audio` 和 `AudioIO`，由安装器写入摄像头和麦克风用途说明 |

入口和脚本间的通信见 [macos/windows.m](macos/windows.m)。适配脚本通过 `LAOH_RUNTIME`、`LAOH_PROFILE`、`LAOH_DATA_ROOT` 和 `LAOH_APP_NAME` 获取当前环境。程序位于适配目录旁的 `program/`。适配脚本以当前用户身份执行，构建前请审阅全部内容。

### 窗口名称

[共享窗口入口](macos/window_host.py)读取安装时选择的应用名。普通独立窗口的完整标题匹配 `defaultName`、`defaultExecutable`、第一个可执行文件的文件名或 `windowTitles` 中任意一项时，macOS 使用该应用名。标题变化时重新匹配，保留文档名和网页名。弹窗和对话框保留原始标题。适配包继续使用 Xpra 的 `--title=@title@`。

### 子进程名称

安装器在应用的 `Contents/Helpers` 中为 `app`、`node` 和每个独立组件创建 APFS 写时复制副本。macOS 从入口文件名读取短进程名。启动器在每次运行时根据应用当前位置计算 `LAOH_HELPER_PREFIX`，其中包含路径和适合短进程名的应用名前缀。

适配脚本通过 `process.env.LAOH_HELPER_PREFIX + '-' + role` 启动相应组件。Linux 主程序使用 `app`，其派生进程复用这一入口，按 PID 区分。将主程序放在 `binaries` 首项，其余条目仅供安装器检查必需的可执行文件。

[构建脚本](build/compile.py)直接编译固定提交的 hl。hl 会用传入的 ELF 文件名设置长进程名，并附加架构。适配脚本在本次会话的私有目录中创建指向原程序的符号链接，用 `LAOH_APP_NAME` 和角色组成链接名，再把该路径传给 hl。链接目录留在 Linux 挂载范围外，随会话回收。接入依赖 `argv[0]` 的程序时，需核对它能否从该路径启动。

启动器从 AppKit 读取桌面边界，给适配脚本传入以点为单位的 `LAOH_DESKTOP_WIDTH`、`LAOH_DESKTOP_HEIGHT` 和最大的 `LAOH_DESKTOP_SCALE`。适配脚本按应用需要换算像素，无需另启进程查询显示器。

### 系统光标和字体

Xpra 的 Mac 客户端直接使用 Quartz 的标准光标。保留光标转发，桌面倍率只参与应用自绘光标的位图和热点换算。验证时在 1× 和 2× 屏幕间移动窗口，对比普通箭头、链接手形、文本选择和四边缩放的尺寸与点击位置。

启动器通过 CoreText 取得本机系统字体路径。适配包向负责组装 hl 参数的宿主进程传递 `LAOH_SYSTEM_FONTS`，从运行环境的 `share/fonts.mjs` 导入 [fontBindings](guest/fonts.mjs)，每个会话调用一次 `fontBindings(session)`。在只读根目录之后为每个返回值追加一对 `--bind` 和路径参数。会话退出时随私有目录回收空的挂载点。Linux 应用无需接收这个环境变量。

hl 为只读共享映射固定内存页时需要在宿主以读写方式打开同一个文件。系统字体原件无法这样打开。启动器在当前用户的 `~/Library/Caches/Linux App on HL/system-fonts` 下按文件名保留一份副本，源文件大小或时间变化时原子替换。只向客户程序逐个挂载只读文件。验证时需在 Linux 进程中实际读取字体，将 `mmap` 的保护位设为 `PROT_READ`，映射标志设为 `MAP_SHARED`。单独检查字体匹配无法发现映射失败。

[Fontconfig 规则](guest/52-macos.conf)处理通用界面字体，应用指定的字体和网页自带字体仍由应用选择。若 Qt 主程序需要隐藏某个字体族，适配包可用 `FONTCONFIG_FILE` 为它单独加载包含系统规则的配置，并在网页组件的启动脚本中清除该变量。将这类规则挂到 `/etc/fonts/local.conf` 会改变所有子进程可见的字体。

[字体映射测试](tests/verify-fonts.mjs)用安装后的 hl 检查共享读取和拒绝写入。用与应用相同的挂载和语言环境执行 `fc-match 'sans-serif:lang=zh-cn:charset=4e2d'` 和 `fc-match 'sans-serif:lang=zh-cn:charset=0041'` 检查中文与西文，再检查实际应用加载的字体文件。

### 接入 macOS 输入法

[输入法组件](ime)由运行环境构建，应用适配包负责接入。Mac 在 Xpra 转发按键前使用当前系统输入法组词和选词。Fcitx5 负责把预编辑和提交交给有焦点的 Linux 输入框。两端共用 [wire.h](ime/wire.h)，每次切换焦点或重置输入框都会更新代号，旧代号的编辑会被丢弃。

1. 在适配包的 `processRoles` 中加入 `Fcitx5`。先启动 Xorg 和私有 D-Bus。将应用可访问的总线放在 `/run/ime/bus`，只给显示服务映射整个会话 `run` 目录。
2. 从运行环境的 `share/ime/session.mjs` 调用 [startInput](ime/session.mjs)。传入 Linux 根目录 `root`、私有目录 `session`、Linux 总线路径 `bus`、启动显示进程的 `displayProcess`、等待就绪的 `ready` 和 Mac 渲染器环境对象 `env`。函数写入 `LAOH_INPUT_SOCKET` 并返回 Fcitx5 子进程。应用启动环境使用同一模块的 `inputEnvironment` 和相同的 `DBUS_SESSION_BUS_ADDRESS`。
3. 渲染器的 Python 搜索路径包含运行环境的 `share`。创建 Xpra 窗口前，从 [ime.host](ime/host.py) 调用 `connect(dpr)`，倍率使用 X11 像素与 Mac 点数之比。在渲染器退出的 `finally` 中调用它返回的清理函数。
4. 启动应用前等 Fcitx5 发出 `LAOH input connected`，这表示双方已确认协议版本。退出时先停止应用，再结束 Fcitx5 和总线。输入框未获得焦点时，`fcitx5-remote -n` 可以返回空值。

验证时，在独立输入框用 Mac 拼音键入 `n` 后按 Esc，再输入 `nihao` 并用空格选词。确认预编辑能取消、只提交一次“你好”，组词期间的回车不会触发表单提交。还要检查换焦点、快捷键、英文输入和跨屏时的候选位置。Qt、GTK、XIM 和浏览器内嵌编辑器的输入法接入情况需要分别确认。

### 接入摄像头和音频

会话脚本从运行环境的 [share/media/session.mjs](media/session.mjs) 导入 `startMedia`。准备好会话目录和机器标识后调用 `const connect = await startMedia({ root, session, displayProcess, ready, env })`，把 `env` 发给 Mac 窗口进程。窗口完成初始化后、放行 Linux 主程序前执行 `await connect()`。窗口冷启动和音频服务握手分别计时。Mac 主进程正常关闭音频接口时，`AudioIO` 以 0 退出。

应用启动脚本从相同模块导入 `connectMedia`，在组装 hl 的参数和环境变量时调用 `connectMedia({ root, session, args, env })`。应用使用 PulseAudio 或 ALSA 默认设备，录音源为 `macos_input`。只有该源实际进入录音状态时，Mac 才请求麦克风权限。保留 Xpra 自身的音视频转发关闭。

摄像头通过 `--camera` 接入 hl。应用可通过 libudev 枚举 `/dev/video0`，使用单平面 V4L2 的 MMAP 队列获取 NV12、I420、YUYV 或 UYVY。只有 `VIDIOC_STREAMON` 请求设备访问。停流、断开连接或设备中断时释放会话。

调试时按窗口进程 PID 过滤运行环境 `media.dylib` 的 `LAOH media` 调试事件。对比主进程启动、接口就绪、设备请求、首帧或首个音频缓冲区、停止的时间。启动检查与用户实际使用分开，离屏检查不打开输入设备。

### 接入通知、默认浏览器和原生文件面板

[通知服务](portal/notifications.py)在应用的私有总线上提供 [org.freedesktop.Notifications](https://specifications.freedesktop.org/notification-spec/latest/protocol.html) 和 [org.freedesktop.portal.Notification](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Notification.html) 版本 1。默认启用，调用 `prepareFiles` 时可传入 `notifications: false`。让 Xpra 两端保留 `--notifications=no`，避免多个服务争用总线名称。

通知支持纯文本、静默、系统提示音、替换、撤回、超时、默认操作和最多四个按钮。低优先级通知静默进入通知中心。相同发送者可以用原 ID 更新通知。Mac 接收按钮文字，操作名和目标参数留在 Linux 会话里，操作由原发送者接收。已注册的 GApplication 可通过 `app.` 操作接收 `ActivateAction`。每个会话保留最近 128 项，正常退出时撤回。离屏启动检查不会触发授权。

有些应用用 X11 的 `_NET_WM_STATE_DEMANDS_ATTENTION` 请求用户查看窗口。确认实际信号后，适配包可在 Mac 端调用 `portal.host.connect(window_attention="你有新消息，点击查看。")`。仅在窗口从普通状态进入提醒状态时通知一次，点击可唤起请求窗口。提醒解除或窗口销毁时撤回。窗口请求本身没有标题、正文和会话 ID，提示文字由适配包提供。若应用已通过 D-Bus 发送同一事件，保留默认的 `connect()`，避免重复提醒。

HTTP 和 HTTPS 的 [GIO 默认处理器](guest/io.github.laoh.Browser.desktop) 通过 D-Bus 直接调用会话中的 `org.freedesktop.Application.Open`，每次接收一个链接，无需创建子进程。显式执行 [xdg-open](guest/xdg-open.c) 的应用会启动一个 ARM64 原生程序，它使用运行环境已有的 libsystemd 调用同一个方法，等 Mac 接受请求后返回成功。应用也可以直接调用 [OpenURI](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.OpenURI.html) 的 `OpenURI` 方法。仅支持版本 1 的网页打开操作，不提供应用选择器。

使用下方会话接入方式时默认开启浏览器功能，可在调用 `prepareFiles` 时传入 `openBrowser: false` 关闭。应用应保留 `/usr/bin`、`/etc/xdg`、`/usr/share` 的命令与桌面配置查找路径。

先确认目标应用使用 [XDG FileChooser](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.FileChooser.html) 的 `OpenFile`、`SaveFile` 或 [FileManager1](https://www.freedesktop.org/wiki/Specifications/file-manager-interface/) 的 `ShowItems`、`ShowFolders`。自绘窗口、批量保存 `SaveFiles` 和自定义选项 `choices` 不在当前支持范围内。

1. 在适配脚本中从运行环境的 `share/portal/session.mjs` 导入 [prepareFiles](portal/session.mjs)，传入运行目录、独立会话目录、映射到 `/home/user` 的宿主目录、Linux 会话总线套接字路径、`profile.fileAccess` 和离屏检查标记。只使用通知或浏览器时可省略文件权限。所有功能都关闭时返回 `null`。
2. Linux 显示进程应用 `displayBind` 和 `displayEnv`，将 `/opt/laoh` 加入 `PYTHONPATH`。在 Python 参数中的 Xpra 脚本路径前插入 `displayArgs`。[Linux 端](portal/guest.py)复用 Xpra 的 GLib 事件循环。会话总线应使用私有 Unix 套接字并启用 EXTERNAL 认证。
3. Mac 渲染进程合入 `rendererEnv`，将运行目录下的 `share` 加入 `PYTHONPATH`。在主线程启动事件循环前调用 [portal.host.connect()](portal/host.py)，退出时调用返回对象的 `close()`。
4. 收到 `LAOH file portal ready` 后启动应用。应用沿用会话总线，仅在有 `guestBind` 时增加 `--bind` 和对应参数。不要将会话根目录、授权记录或渲染进程的套接字挂给应用。GTK 的 `GtkFileChooserNative` 可在应用环境中设置 `GTK_USE_PORTAL=1`，支持该平台插件的 Qt 应用可设置 `QT_QPA_PLATFORMTHEME=xdgdesktopportal`。逐个确认目标应用的实际入口。

[文件映射](portal/documents.py)返回 `file:///run/doc/<令牌>/<文件名>`。单个请求最多选择 128 项，会话最多保留 4096 份授权。保存时临时同级文件放在会话目录，使用原子替换的应用跨卷保存时可能失败。文件操作和路径记录的范围见[安全说明](SECURITY.md)。

## 本地验收

[音视频检查程序](tests/check-guest-media.c)仅供手动调试，不随应用安装。使用 Linux ARM64 头文件编译，链接 `libudev`、`libpulse-simple`、`libpulse` 和 `libasound`，在使用相同 `connectMedia` 挂载的隔离环境中执行。默认只检查设备枚举、映射、回收和静音播放。指定 `--camera` 会实际取 12 帧，指定 `--microphone` 会实际读取约 0.3 秒的声音，均需事先征得使用者同意。验证启动时的权限行为时，保持检查程序关闭。

通知测试通过真实的 Linux 会话总线发送请求，在 Mac 端模拟授权后的操作和关闭回调。验证系统投递时从已安装应用的 Linux 会话发送无敏感内容的通知，保持发送进程运行并订阅操作和关闭信号。可用 `open --env LAOH_TRACE_NOTIFICATIONS=1 /Applications/Relay.app` 启动已退出的 Relay，在应用日志中查看 `Desktop notification` 开头的授权和投递状态。验证完成后正常退出并重新打开应用以关闭诊断。

从应用官方渠道获取与适配包匹配的 ARM64 deb，将下面的示例路径替换为实际路径。检查会在临时目录安装、改名、复用运行环境、测试拒绝覆盖，并在移动应用后并发检查显示。检查使用本地发布附件，供应商文件按固定地址和摘要获取。若已有全部固定版本的 Node、Xpra、Debian 和 MoltenVK 原包，可把 `LAOH_VENDOR_DIR` 指向它们所在的目录，校验仍会执行。

```sh
./tests/verify-install.zsh dist/local ~/Downloads/app_arm64.deb
```

安装验收还会运行 [verify-portal.zsh](tests/verify-portal.zsh)，也可单独传入本次构建的运行环境目录。它在私有 Xorg 和 D-Bus 会话中运行真实 GTK 和 GIO 客户端，检查 AppKit 面板配置、文件授权、子进程访问、原子替换、取消、Finder 路径限制和网页链接交接。测试用临时文件模拟选择，只在内存中核对 Finder 目标和浏览器地址。真实面板显示、Finder 激活和外部浏览器启动需在目标应用中另行验证。

已安装的应用也可以独立执行离屏检查。将 `app` 设为实际应用路径，入口名称从应用的 `Info.plist` 读取。

```sh
app="$HOME/Applications/工作台.app"
entry=$(/usr/bin/plutil -extract CFBundleExecutable raw -o - "$app/Contents/Info.plist")
"$app/Contents/MacOS/$entry" --check-display
```

检查通过时，应用菜单名称、Xpra 两端版本、输入法和应用动态库解析应正常，MIT-SHM 两帧都应输出 `0 mismatches`，退出码为 0。适配脚本在离屏模式下应使用独立会话和临时数据，关闭剪贴板，不启动目标应用。还需在真实应用中验证窗口、输入、剪贴板、跨显示器行为和应用的关键操作。

## 更新和发布

- 更新软件包时，从 Debian 的已签名 InRelease 核对对应 Packages、Sources 索引。更新 [packages.sha256](build/packages.sha256) 和 [sources.sha256](build/sources.sha256)，保持二进制包的 Source 字段与源包版本一致。构建器验证构建与运行输入，按每个包的 URL、字节数和 SHA-256 生成安装清单。源码索引仅供查阅。
- 更新 Xpra 时，同时核对官方 macOS 和 Linux 发行包、Python ABI、上游基线及 Fork 的差异。构建器提取修改的 Python 模块和明确列出的两个适配脚本，遇到其他新增、删除、重命名或二进制变动时会停止。
- 更新图形组件时，核对 [hl 的构建输入](https://github.com/hanger-source/hyper-linux/tree/2f1c0a7880cee148b742a116244e2ee91cf0e472/tools/venus)、Xpra 包内 libepoxy 的导出符号，以及 MoltenVK 的 Homebrew ARM64 包版本、大小和 SHA-256。用独立显示会话验证 GPU 助手不依赖构建机的 Homebrew 目录。
- 新软件包需要独立适配和真实验证。安装器只接受构建时收录的安装包摘要，下载后校验对应适配包的摘要。仅更新适配包不会改变共享运行库的标识。
- 发布安装器 ZIP、项目构建的 `runtime-*.tar.xz`、每个应用的 `*-profile.tar.gz` 和 `SHA256SUMS`。保留主项目的版本标签、Fork 的固定提交和第三方许可声明。原版 Node、Xpra 和 Debian 软件包由用户直接从上游下载。核对 [第三方许可](THIRD_PARTY.md) 和 [安全说明](SECURITY.md)。

提交问题时请说明应用及其版本、运行环境版本、系统版本和最短复现步骤。不要提交含个人信息的截图、认证材料或原始崩溃转储。涉及尺寸问题时，请给出显示器倍率，区分 Mac 逻辑点、Linux 像素、客户区和外框。
