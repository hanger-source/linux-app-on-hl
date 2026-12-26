"""Build only the guest components and configuration maintained here."""

from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent
ARCH = "aarch64-linux-gnu"
HEADERS = {"libc6-dev", "linux-libc-dev", "libpciaccess-dev", "libpixman-1-dev", "libpulse-dev",
           "libfcitx5core-dev", "libfcitx5config-dev", "libfcitx5utils-dev", "libstdc++-12-dev",
           "x11proto-dev", "xserver-xorg-dev"}


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def extract_deb(package, destination, *members):
    with subprocess.Popen(["/usr/bin/tar", "-xOf", package, "data.tar.xz"],
                          stdout=subprocess.PIPE) as archive:
        result = subprocess.run(["/usr/bin/tar", "-xf", "-", "--no-same-owner",
                                 "-C", destination, *members], stdin=archive.stdout)
        archive.stdout.close()
        result.check_returncode()
        if archive.wait():
            raise RuntimeError(f"读取 {package.name} 的负载失败")


def prepare_root(root):
    for directory in ("home/user", "dev/shm", "run", "tmp", "var/lib/dbus", "etc/X11",
                      "opt", "etc/ssl/certs", "usr/lib/xorg/modules/drivers"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    (root / "etc/passwd").write_text("root:x:0:0:root:/root:/bin/sh\nuser:x:1000:1000::/home/user:/bin/sh\n")
    (root / "etc/group").write_text("root:x:0:\nuser:x:1000:\n")
    (root / "etc/hosts").write_text("127.0.0.1 localhost\n::1 localhost\n")
    (root / "etc/nsswitch.conf").write_text("passwd: files\ngroup: files\nhosts: files dns\n")
    (root / "etc/profile").write_text("export PATH=/usr/bin:/bin\n")
    (root / "etc/os-release").write_text('ID=debian\nVERSION_ID="12"\nVERSION_CODENAME=bookworm\n')
    shutil.copyfile(ROOT / "guest/xorg-dummy.conf", root / "etc/X11/xorg.conf")
    for destination in ("usr/share/applications/io.github.laoh.Browser.desktop",
                        "etc/xdg/mimeapps.list", "etc/fonts/conf.d/52-macos.conf"):
        target = root / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "guest" / target.name, target)


def build_driver(source, xpra, root, headers, work):
    run("/usr/bin/tar", "-xf", source, "-C", work)
    driver = work / "xf86-video-dummy-0.4.0"
    for patch in ("0002-Constant-DPI.patch", "0006-Dummy-Disconnect.patch"):
        run("/usr/bin/patch", "-f", "-F", "0", "-p1",
            "-i", xpra / "packaging/debian/xserver-xorg-video-dummy/patches" / patch, cwd=driver)
    objects = []
    for name in ("dummy_driver", "dummy_cursor"):
        obj = work / (name + ".o")
        run("xcrun", "clang", "--target=" + ARCH, f"--sysroot={headers}",
            "-include", headers / "usr/include/xorg/xorg-server.h", "-fPIC", "-fvisibility=hidden",
            "-DPACKAGE_VERSION_MAJOR=0", "-DPACKAGE_VERSION_MINOR=4", "-DPACKAGE_VERSION_PATCHLEVEL=0",
            "-I", headers / "usr/include/xorg", "-I", headers / "usr/include",
            "-I", headers / "usr/include/pixman-1", "-c", driver / "src" / (name + ".c"), "-o", obj)
        objects.append(obj)
    run("ld.lld", "-shared", "--soname=dummy_drv.so", "-o",
        root / "usr/lib/xorg/modules/drivers/dummy_drv.so", *objects)
    doc = root / "usr/share/doc/xserver-xorg-video-dummy"
    doc.mkdir(parents=True)
    shutil.copyfile(driver / "COPYING", doc / "copyright")


def build_program(source, root, output, work, *libraries):
    obj = work / (output.name + ".o")
    output.parent.mkdir(parents=True, exist_ok=True)
    run("xcrun", "clang", "--target=" + ARCH, "-fno-stack-protector", "-ffreestanding",
        "-O2", "-Wall", "-Wextra", "-Werror", "-c", ROOT / source, "-o", obj)
    run("ld.lld", "-e", "_start", "--dynamic-linker=/lib/ld-linux-aarch64.so.1",
        obj, *(root / "usr/lib" / ARCH / lib for lib in libraries),
        root / "lib" / ARCH / "libc.so.6", "-o", output)


def build_input(headers, libraries, root, work):
    include = headers / "usr/include"
    fcitx = include / "Fcitx5"
    obj = work / "fcitx.o"
    run("xcrun", "clang++", "--target=" + ARCH, f"--sysroot={headers}",
        "-std=c++17", "-O2", "-fPIC", "-fvisibility=hidden", "-Wall", "-Wextra", "-Werror",
        "-nostdinc++", "-isystem", include / "c++/12", "-isystem", include / ARCH / "c++/12",
        "-isystem", fcitx / "Core", "-isystem", fcitx / "Config", "-isystem", fcitx / "Utils",
        "-c", ROOT / "ime/fcitx.cpp", "-o", obj)
    output = root / "usr/lib" / ARCH / "fcitx5/liblaoh.so"
    output.parent.mkdir(parents=True, exist_ok=True)
    libs = libraries / "usr/lib" / ARCH
    run("ld.lld", "-shared", "-z", "defs", "-z", "now", "--soname=liblaoh.so",
        "-o", output, obj, libs / "libFcitx5Core.so.7", libs / "libFcitx5Utils.so.2",
        libs / "libstdc++.so.6", libraries / "lib" / ARCH / "libgcc_s.so.1",
        libraries / "lib" / ARCH / "libc.so.6")
    config = root / "usr/share/fcitx5/addon/laoh.conf"
    config.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "ime/laoh.conf", config)


def build_audio(headers, libraries, root, work):
    include = headers / "usr/include" / ARCH
    crt = headers / "usr/lib" / ARCH
    obj = work / "streams.o"
    run("xcrun", "clang", "--target=" + ARCH, f"--sysroot={headers}",
        "-isystem", include, "-O2", "-Wall", "-Wextra", "-Werror", "-fPIE",
        "-c", ROOT / "media/streams.c", "-o", obj)
    program = root / "usr/libexec/laoh-audio"
    program.parent.mkdir(parents=True, exist_ok=True)
    run("ld.lld", "-pie", "--dynamic-linker=/lib/ld-linux-aarch64.so.1",
        crt / "Scrt1.o", crt / "crti.o", obj, libraries / "usr/lib" / ARCH / "libpulse.so.0",
        libraries / "lib" / ARCH / "libc.so.6", crt / "libc_nonshared.a", crt / "crtn.o",
        "-o", program)
    dest = root / "usr/share/laoh"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "media/audio.pa", dest / "audio.pa")


def build_root(packages, work, xpra, runtime):
    # The linker and compiler need a small sysroot. Neither build inputs nor
    # vendor binary packages go into the release archive.
    headers = work / "headers"
    libraries = work / "libraries"
    headers.mkdir()
    libraries.mkdir()
    for package in packages:
        name = package.name.split("_")[0]
        if name in HEADERS:
            extract_deb(package, headers)
        elif name in {"libc6", "libpulse0", "libxcb1", "libxcb-shm0", "libsystemd0", "libfcitx5core7",
                      "libfcitx5utils2", "libstdc++6", "libgcc-s1"}:
            extract_deb(package, libraries)
    root = runtime / "root"
    prepare_root(root)
    build_input(headers, libraries, root, work)
    build_audio(headers, libraries, root, work)
    build_driver(next(p for p in packages if p.name.endswith(".orig.tar.gz")), xpra, root, headers, work)
    build_program("tests/check-guest-mitshm.c", libraries, runtime / "bin/check-guest-mitshm",
                  work, "libxcb-shm.so.0", "libxcb.so.1")
    build_program("guest/xdg-open.c", libraries, root / "usr/bin/xdg-open", work, "libsystemd.so.0")
