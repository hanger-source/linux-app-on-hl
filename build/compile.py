"""Produce the native executables and the exact Xpra changes for one runtime."""

import json
from pathlib import Path
import shutil
import subprocess
import sysconfig

from linux import ROOT, run

VERSIONS = json.loads((ROOT / "versions.json").read_text())
XPRA_DRIVER = "packaging/debian/xserver-xorg-video-dummy"
XPRA_HOOKS = {"guest/xpra-shm.py", "macos/window_glass.py"}
XPRA_ADAPTER = "packaging/linux-app-on-hl"


def git_tree(checkout, revision, destination, *paths):
    """Use committed content only, even when the maintainer's checkout is dirty."""
    archive = destination.with_suffix(".tar")
    run("git", "-C", checkout, "archive", "--format=tar", "-o", archive, revision, "--", *paths)
    destination.mkdir()
    run("/usr/bin/tar", "-xf", archive, "-C", destination)


def prepare_forks(hl, xpra, work, runtime):
    bin_dir = runtime / "bin"
    bin_dir.mkdir(parents=True)
    notices = runtime / "licenses"
    notices.mkdir()
    rev = VERSIONS["hyper-linux"]["commit"]
    tree = work / "hyper-linux"
    git_tree(hl, rev, tree)
    run("make", "-C", tree, "hl", "VERSION=linux-app-on-hl-" + rev[:12])
    shutil.copy2(tree / "_build/hl", bin_dir / "hl")
    shutil.copyfile(tree / "LICENSE", notices / "hyper-linux.txt")
    run("/usr/bin/codesign", "--verify", "--strict", bin_dir / "hl")

    ref = VERSIONS["xpra"]
    changes = subprocess.check_output([
        "git", "-C", xpra, "diff", "--name-status", ref["base"], ref["commit"],
    ], text=True).splitlines()
    paths = []
    for line in changes:
        status, path = line.split("\t")
        if status == "A" and path in {f"{XPRA_ADAPTER}/{item}" for item in XPRA_HOOKS}:
            continue
        if status != "M" or not path.startswith("xpra/") or not path.endswith(".py"):
            raise ValueError(f"请检查 Xpra 运行包的文件对应关系 {line}")
        paths.append(path)
    tree = work / "xpra"
    git_tree(xpra, ref["commit"], tree, "COPYING", XPRA_DRIVER, XPRA_ADAPTER, *paths)
    shutil.copyfile(tree / "COPYING", notices / "xpra-GPL-2.0.txt")
    shutil.copyfile(tree / XPRA_DRIVER / "copyright", notices / "dummy-driver.txt")
    for path in paths:
        # The Linux build consumes the X11 server modules. The remaining
        # changes are in the GTK client and the macOS platform integration.
        side = "linux" if path.startswith("xpra/x11/") else "mac"
        dest = runtime / "overlay" / side / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        compile((tree / path).read_bytes(), path, "exec")
        shutil.copyfile(tree / path, dest)
    shutil.copyfile(ROOT / "LICENSE", notices / "linux-app-on-hl.txt")
    shutil.copyfile(ROOT / "versions.json", runtime / "versions.json")
    return tree


FLAGS = ["xcrun", "clang", "-arch", "arm64", "-O2", "-Wall", "-Wextra", "-Werror",
         "-fobjc-arc", "-mmacosx-version-min=27.2", "-framework", "AppKit"]


def sign(file):
    run("/usr/bin/codesign", "--force", "-s", "-", file)
    run("/usr/bin/codesign", "--verify", "--strict", file)


def input_client(runtime):
    lib = runtime / "bin/ime.dylib"
    run(*FLAGS, "-dynamiclib", "-framework", "Carbon", ROOT / "ime/macos.m",
        "-Wl,-install_name,@rpath/ime.dylib", "-o", lib)
    sign(lib)
    dest = runtime / "share/ime"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("session.mjs", "host.py"):
        shutil.copyfile(ROOT / "ime" / name, dest / name)


def notification_client(runtime):
    lib = runtime / "bin/notifications.dylib"
    run(*FLAGS, "-dynamiclib", "-framework", "UserNotifications", ROOT / "portal/notifications.m",
        "-Wl,-install_name,@rpath/notifications.dylib", "-o", lib)
    sign(lib)


def media_client(runtime, hl, work):
    dest = runtime / "share/media"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "media/session.mjs", dest / "session.mjs")
    # The Mac owns the open camera and receives Linux ioctl structures.
    # Only this freestanding object uses the guest's arm64 type layouts.
    include = work / "headers/usr/include"
    uapi = work / "v4l2.o"
    run("xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=27.2",
        "-std=gnu11", "-ffreestanding", "-nostdlibinc", "-U__nonnull",
        "-isystem", include / "aarch64-linux-gnu", "-isystem", include,
        "-iquote", hl / "src", "-O2", "-Wall", "-Wextra", "-Werror",
        "-c", ROOT / "media/v4l2.c", "-o", uapi)
    lib = runtime / "bin/media.dylib"
    run(*FLAGS, "-dynamiclib", "-framework", "AVFoundation", "-framework", "CoreMedia",
        "-framework", "CoreVideo", "-framework", "CoreAudio", "-framework", "AudioToolbox",
        "-framework", "Accelerate", "-iquote", hl / "src", ROOT / "media/host.m",
        ROOT / "media/audio.m", ROOT / "media/camera.m", ROOT / "media/pixels.c", uapi,
        "-Wl,-install_name,@rpath/media.dylib",
        "-o", lib)
    sign(lib)


def macos(runtime, mac_package, work):
    # The Apple package is unpacked only for linking. The installer obtains
    # the same unmodified, signed package from the publisher.
    run("/usr/sbin/pkgutil", "--check-signature", mac_package, stdout=subprocess.DEVNULL)
    package = work / "xpra-mac"
    run("/usr/sbin/pkgutil", "--expand-full", mac_package, package)
    frameworks = package / "base.pkg/Payload/Applications/Xpra.app/Contents/Frameworks"
    input_client(runtime)
    notification_client(runtime)
    media_client(runtime, work / "hyper-linux", work)
    window_client(runtime, frameworks)


def window_client(runtime, frameworks):
    shutil.copyfile(ROOT / "guest/fonts.mjs", runtime / "share/fonts.mjs")
    shutil.copyfile(ROOT / "macos/window_host.py", runtime / "share/window_host.py")
    lib = runtime / "bin/windows.dylib"
    run(*FLAGS, "-dynamiclib", "-framework", "CoreText", "-I", sysconfig.get_path("include"), ROOT / "macos/windows.m",
        "-L", frameworks, "-lpython3.14", "-Wl,-install_name,@rpath/windows.dylib",
        "-Wl,-rpath,@loader_path/../mac/Contents/Frameworks", "-o", lib)
    run("xcrun", "install_name_tool", "-change", "@loader_path/libpython3.14.dylib",
        "@rpath/libpython3.14.dylib", lib)
    sign(lib)


def launcher(output):
    # Python extension dependencies use the main executable's runpath.
    # The installer hard-links the matching runtime libraries into the bundle.
    run(*FLAGS, ROOT / "macos/entry.m", "-Wl,-rpath,@executable_path/../Frameworks", "-o", output)
    sign(output)
