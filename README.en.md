# Linux App on HL

[中文](README.md) · [Downloads](https://github.com/hanger-source/linux-app-on-hl/releases) · [Building and contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

Run selected Linux ARM64 desktop applications on Apple Silicon macOS. The online installer turns a supported Linux package into a Finder and Dock application. Applications sharing a runtime version use the same program files. Each session has separate processes, display sockets and data.

**WeChat for Linux 4.1.13.29 ARM64 is the only supported package in this release.** This independent project is unaffiliated with Tencent. You provide the software and its icon. No Linux distribution, XQuartz, Homebrew or build tools are required for installation.

## Install

Use an Apple Silicon Mac running macOS 27.2 or later. Development took place on macOS 27.2.1. Allow about 5 GiB for downloads, extraction and installation. Use a native terminal as a regular user.

1. Download the [macOS ARM64 installer](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.1.0/linux-app-on-hl-0.1.0-macos-arm64.zip). Verify the ZIP against its entry in [SHA256SUMS](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.1.0/SHA256SUMS) and extract it. The installer fetches about 345 MiB on first use.
2. Get the **ARM deb** from the [official WeChat site](https://linux.weixin.qq.com/). The installer matches the file's SHA-256 locally and downloads the corresponding profile from the same release. If the vendor has replaced the download, wait for a matching profile.
3. Open Terminal and run the following, adjusting the file paths as needed.

```sh
cd ~/Downloads/linux-app-on-hl-0.1.0-macos-arm64
./install.zsh ~/Downloads/WeChatLinux_arm64.deb
```

The installer verifies the downloads, extracts the app locally, signs the bundle and checks the display, input method and shared libraries off-screen. It does not upload the package, log in or read existing chats. Open **Linux 微信** in `~/Applications` and sign in yourself. You can then remove the installer and the original deb.

On first use the installer downloads the project's compiled components and matching profile from GitHub Releases. It fetches pinned packages directly from nodejs.org, xpra.org, deb.debian.org and security.debian.org, verifies each digest and assembles the shared runtime locally. Project binaries are signed ad hoc. There is no Developer ID signature or Apple notarization. Your Mac's security policy may prevent execution.

## Customize or upgrade

```sh
./install.zsh ~/Downloads/WeChatLinux_arm64.deb \
  --name "Work Chat" --process-name WorkChat --icon ~/Pictures/chat.png
```

| Option | Effect |
| --- | --- |
| `--name` | Application filename, Finder name and application menu. Default is `Linux 微信` |
| `--process-name` | macOS main executable and process name. Default is `WeChat`. Linux processes and helpers keep their own names |
| `--icon` | Local `.icns` file or square PNG. The default icon comes from your deb |
| `--prune` | Run `./install.zsh --prune` separately to move unused, unreferenced runtime versions to the Trash |

Quit the application and run the new installer to update. The bundle identifier and data directory stay fixed across upgrades and renames. Omitted name and icon options retain your previous choices. This manages a single WeChat installation per user. A different app at the same path is left untouched.

## Scope and limitations

- Separate macOS windows, Dock restore, Pinyin, host time zone and two-way text and image clipboard support. Tap left Shift to switch input languages.
- Mini programs and links currently fail to open. Display changes may misplace windows. Some popovers may render incompletely.
- Xpra file forwarding, host URL opening, microphone and webcam channels are disabled. Other Linux apps, other WeChat packages and Intel Macs are untested.
- The WeChat helper needs `--no-sandbox`. Xpra's parser-thread seccomp filter does not load under hl. Network access and clipboard sharing remain enabled. Read [the security notes](SECURITY.md) before use.

### Importing chats after the first sign-in

The desktop import screen may say your phone does not support importing chats this way. Once you have confirmed that no import or transfer is running, quit WeChat from the app menu, reopen it, sign in and try the desktop import again. This resolved one observed case without reinstalling the app or clearing any data.

## Files and runtime

| Location | Contents |
| --- | --- |
| `~/Applications/<app name>.app` | Native entry point, Linux WeChat, icon and application profile |
| `~/Library/Application Support/Linux App on HL/Runtimes/<version>/` | Shared hl, Xorg, Xpra, input method, Node and Linux libraries |
| `~/Library/Application Support/Linux App on HL/Apps/wechat/` | Private WeChat home, chats, device identity and Pinyin data |
| `~/Library/Logs/Linux App on HL/wechat/last-failure.json` | Most recent failure summary |

The guest home `/home/user` maps to `~/Library/Application Support/Linux App on HL/Apps/wechat/home/` on the Mac. The profile identifier fixes this location. Renaming the app leaves it unchanged. The installer has no custom home option.

You can move the installed app from `~/Applications` to `/Applications` on the same volume. Keep the filename unchanged so the installer can update it in place if you have write access. The runtime and data belong to the installing user. Reinstall for another account or Mac. Copying only the bundle omits the runtime and user data. Quit and move the app to the Trash to uninstall. User data stays in place, and referenced runtimes are retained.

## How it works

[hyper-linux](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) runs Linux processes using Hypervisor.framework and translates system calls without booting a full Linux guest. Linux WeChat connects to Xorg dummy. [Xpra](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) forwards individual windows over a local Unix socket to the macOS client. The main application owns AppKit menus and the Dock identity.

Each application profile ships exclusively as a separate `*-profile.tar.gz` release asset. It contains the package metadata, paths, naming defaults and readable startup scripts. The CLI carries a verified download index and installs the matching profile inside the generated application.

[versions.json](versions.json) pins both forks and the matching vendor packages. Each fork can track upstream independently. Branch changes have no effect on installed apps until a new combination is tested, released and installed.

Original project code is [Apache-2.0](LICENSE). Xpra's GPL terms and third-party licenses still apply. This grant excludes WeChat, trademarks and icons. See [third-party notices](THIRD_PARTY.md).
