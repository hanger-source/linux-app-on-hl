# Linux App on HL

[中文](README.md) · [Downloads and release notes](https://github.com/hanger-source/linux-app-on-hl/releases/latest) · [Build and contribute](CONTRIBUTING.md) · [Security](SECURITY.md)

Run Linux ARM64 desktop apps on an Apple Silicon Mac. **hyper-linux** runs the Linux processes. **Xpra** brings their individual windows to the macOS desktop. The installer turns a supported `.deb` into a Finder and Dock app without booting a full Linux VM.

Each app has its own processes, display session and data directory. Apps using the same runtime version share the files for hl, Xorg, Xpra, the input method and the base libraries.

Graphics-enabled profiles can use Mesa Venus and MoltenVK to submit Vulkan commands to the Apple GPU. Xpra can share window buffers with the Mac client for Metal presentation. Some apps still read pixels back into memory and use significant CPU time.

## Install

You need Apple Silicon, macOS 27.2 or later, a network connection and about 5 GiB of free space. Installation requires no Homebrew, XQuartz, build tools or administrator privileges.

1. Get the **ARM64 deb** from the application publisher. Check the [v0.2.10 release notes](https://github.com/hanger-source/linux-app-on-hl/releases/tag/v0.2.10) for supported package hashes and limitations. The installer matches the original deb's SHA-256 to a profile filename.
2. Download the [macOS ARM64 installer](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.2.10/linux-app-on-hl-0.2.10-macos-arm64.zip). Verify the ZIP against its entry in [SHA256SUMS](https://github.com/hanger-source/linux-app-on-hl/releases/download/v0.2.10/SHA256SUMS) and extract it. The installer fetches the matching profile and runtime automatically.
3. Open Terminal as a regular user. Replace `app_arm64.deb` below with the actual filename or drag the package into Terminal to insert its path.

```sh
cd ~/Downloads/linux-app-on-hl-0.2.10-macos-arm64
./install.zsh ~/Downloads/app_arm64.deb
```

The first install downloads about 345 MiB. The installer verifies the files, assembles the shared runtime, extracts the app and checks the display, input method and libraries off-screen. Open the new app in `~/Applications` using Finder. You can then remove the installer and the original `.deb`.

Project binaries are signed ad hoc and have not been notarized by Apple. Apps can use the network and exchange clipboard contents with macOS. Use trusted software and read the [security notes](SECURITY.md) before installing.

## Upgrading

Quit the app and run the following command in a newer installer that lists `--upgrade` in its help. Use the profile ID. For example, WeChat still uses `wechat` if you renamed the app to Relay.

```sh
./install.zsh --upgrade wechat
```

You can upgrade without the original `.deb` if the release supports the installed application package. To change the application version, pass the new `.deb` as for a first install. Both paths preserve the name, process name, icon and user data.

The installer can reuse unchanged application files, profiles and dependencies from official installations starting with v0.2.10. It verifies new downloads, skips an up-to-date installation and stages changes separately before replacing the app.

## Customize an app

```sh
./install.zsh ~/Downloads/app_arm64.deb \
  --name "My Desk" --process-name Workbench --icon ~/Pictures/app.png
```

| Option | Effect |
| --- | --- |
| `--name` | Sets the bundle filename, Finder name, application menu title, main window name and child process prefix. Omit the `.app` suffix |
| `--process-name` | Names the macOS executable and main process |
| `--icon` | Uses a local `.icns` file or square `.png` image |

The installed name replaces the default app title in macOS window previews. Document, web page and dialog titles stay intact.

Press `⌘M` or choose **Window → Minimize** to send the current window to the Dock. This also works in apps that draw their own title bars.

In this example the Mac process is `Workbench`. The Linux application and its child processes share the name `My Desk-app`. Use their PIDs to tell them apart. Independently launched components have names such as `My Desk-Xorg`, `My Desk-Xpra` and `My Desk-node`.

macOS limits short process names to 16 bytes, so the installer shortens long prefixes. Some tools also show the architecture suffix added by hl, such as `(aarch64-linux)`.

The profile supplies the default names. The installer extracts the default icon from your package. To rename, change the icon or upgrade, quit the app and run the installer again. Omitted options preserve the saved names and the installed icon. A stable profile ID ties the installation to its data across renames.

## Pointers and fonts

Common pointers for text, links, resizing and navigation follow the macOS pointer size. Apps keep their custom and hidden cursors.

Apps with system font support can use PingFang and the Mac system font. Embedded pages can still request specific fonts, including Noto. The runtime mounts the current user's font cache read-only. The installer contains no Apple fonts.

## Using the Mac input method

Apps with the input method bridge follow the current Mac input source. Use the system shortcut to switch input sources. With Pinyin selected, type in a text field, press Space to select a candidate or Esc to cancel.

The bridge handles focused fields and skips fields marked as password, sensitive or input method disabled. Some embedded web editors and mini programs may omit caret coordinates.

## Camera, microphone and speakers

Apps with native media support follow the Mac's default audio devices and select the default camera at the start of each capture session. Both the runtime and the app profile must support this feature.

Starting the media service, listing devices and playing sound leave the inputs closed. When the Linux app starts a video stream or records audio, macOS may ask for permission under the installed app's name. Manage Camera and Microphone separately in System Settings → Privacy & Security.

## Opening links in the Mac default browser

Apps using the desktop portal can send HTTP and HTTPS links to the Mac default browser through actions such as “Open in default browser”. Embedded pages and mini programs stay in the app. The browser uses its own sign-in state and history. Runtimes through v0.2.2 lack this interface.

## Receiving notifications on Mac

Runtimes with the notification component send Linux desktop notifications to macOS Notification Center. Allow notifications for the installed app when macOS first prompts you. Adjust banners, sounds and previews in System Settings → Notifications. Runtimes through v0.2.9 lack this component.

Notifications use the app icon selected at installation. Clicking a notification or a button returns the action to the running Linux app. The app decides what to open. Custom pop-up windows stay inside the app.

Some apps request attention for a window without sending message text. Profiles can supply a fixed alert for these requests. Clicking it brings the window forward. Each continuous request produces one alert.

## Using Mac file panels

Profiles can enable [native file dialogs](portal) and Finder integration. Availability depends on the Linux interface used by each action in the app. Custom file browsers keep their own UI.

| Selection | Access granted for this session |
| --- | --- |
| Open one or more files | Read the selected files only. Other files in the same folder stay private |
| Save a file | Create or replace the chosen file |
| Allow access to a folder | Read, write and delete files and subfolders inside the chosen folder |

Changes affect the original files. Guest paths expire when you quit the app, so you may need to select files again. Copies saved in the app's own data directory remain available.

## How it works

```mermaid
flowchart TB
    subgraph linux["Linux processes · hl"]
        direction LR
        I["Fcitx5"] <-->|D-Bus / XIM| W["Linux app"]
        W -->|X11| X["Xorg dummy"]
        X --> S["Xpra server"]
        W -->|D-Bus| F["File chooser, file manager and web links"]
    end
    subgraph mac["macOS"]
        direction LR
        M["Xpra Mac client"] --> A["Windows and menus"]
        M --> P["File panels, Finder and default browser"]
    end
    linux <-->|Local Unix socket| mac
```

[hyper-linux](https://github.com/hanger-source/hyper-linux/tree/linux-app-on-hl) uses Hypervisor.framework to run Linux ELF programs and translate system calls. The app connects to Xorg dummy over X11. The Linux [Xpra](https://github.com/hanger-source/xpra/tree/linux-app-on-hl) server forwards individual windows to the Mac client over a local Unix socket. The macOS app owns its menus and Dock icon.

| Component | Role |
| --- | --- |
| [Installer](installer) | Matches the local package, verifies and installs the runtime and profile, and creates or updates the `.app` |
| [Shared runtime](versions.json) | Pins both forks and the matching dependencies. Branch changes leave installed apps untouched |
| [Desktop integration](portal) | Delivers notifications and returns actions, opens web links, and manages per-app, per-session file grants |
| [Application profiles](https://github.com/hanger-source/linux-app-on-hl/releases) | Each supported package has a separate `*-profile.tar.gz` release asset with package metadata, naming defaults, paths and session scripts |

You supply the application. The installer fetches project components from GitHub Releases and pinned packages from Node.js, Xpra, Debian and the Tsinghua University mirror for Homebrew bottles. It verifies each download and assembles the runtime locally. See the [contributor guide](CONTRIBUTING.md) for builds and new profiles.

## Files and removal

| Location | Contents |
| --- | --- |
| `~/Applications/<app name>.app` | macOS entry point, Linux application, icon and profile |
| `~/Library/Application Support/Linux App on HL/Runtimes/<runtime ID>/` | Shared executables and dependencies |
| `~/Library/Application Support/Linux App on HL/Apps/<profile ID>/` | Per-app data, organized by the profile |

You can move an app to `/Applications` on the same volume. Keep the filename unchanged so the installer can update it in place if you have write access. Reinstall for a different Mac or user. Copying the bundle alone leaves the shared runtime and user data behind.

To uninstall, quit the app and move the bundle to the Trash. User data stays in place. Run `./install.zsh --prune` from the installer directory to move idle, unreferenced runtime versions to the Trash.

## License

Original code in this repository is licensed under [Apache-2.0](LICENSE). Xpra and other components retain their own licenses. This grant excludes user-supplied applications, icons and trademarks. See [third-party notices](THIRD_PARTY.md).
