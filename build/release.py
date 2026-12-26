#!/usr/bin/env python3.14
"""Build release candidates locally. This program never publishes to GitHub."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

import compile as native
import graphics
import linux
import packages

ROOT = linux.ROOT
VERSION = native.VERSIONS["version"]
DOWNLOAD = f"https://github.com/hanger-source/linux-app-on-hl/releases/download/v{VERSION}/"


def describe(file):
    return {"url": DOWNLOAD + file.name, "sha256": packages.sha256(file), "size": file.stat().st_size}


def add_file(archive, source, name):
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"拒绝打包链接或非普通文件 {source.name}")
    info = tarfile.TarInfo(name)
    info.size = source.stat().st_size
    info.mode = 0o755 if os.access(source, os.X_OK) else 0o644
    with source.open("rb") as stream:
        archive.addfile(info, stream)


def pack_runtime(runtime, output):
    # The guest filesystem is assembled on the user's Mac. This archive
    # contains our build outputs, source overlays, configuration and notices.
    with tarfile.open(output, "x:xz", preset=4) as archive:
        for file in sorted(runtime.rglob("*")):
            name = str(file.relative_to(runtime))
            if file.is_symlink():
                raise ValueError(f"Unexpected link in runtime {name}")
            if file.is_dir():
                directory = tarfile.TarInfo(name)
                directory.type = tarfile.DIRTYPE
                directory.mode = 0o755
                archive.addfile(directory)
            else:
                add_file(archive, file, name)


def package_profiles(directories, output, xpra):
    # Keep the adapters out of the CLI and the shared runtime. Only the
    # package digest and the verified download descriptor travel in the CLI.
    index = {}
    for directory in directories:
        meta = directory / "profile.json"
        profile = json.loads(meta.read_text())
        roles = profile["processRoles"]
        if not isinstance(roles, list):
            raise ValueError("Expected a list of helper process roles")
        names = {"node", "app"}
        for role in roles:
            if (not isinstance(role, str) or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._+-]{0,10}", role)
                    or role.lower() in names):
                raise ValueError("Invalid, reserved or duplicate helper process role")
            names.add(role.lower())
        if not isinstance(profile.get("nativeMedia", False), bool):
            raise ValueError("nativeMedia must be a boolean")
        if profile.get("nativeMedia") and not {"Audio", "AudioIO"}.issubset(roles):
            raise ValueError("Native media needs the Audio and AudioIO roles")
        access = profile.get("fileAccess", [])
        if (not isinstance(access, list) or
                any(op not in ("open", "save", "directory", "reveal") for op in access) or
                len(access) != len(set(access))):
            raise ValueError("Invalid fileAccess operations")
        digest = profile["sha256"]
        if not re.fullmatch("[0-9a-f]{64}", digest) or digest in index:
            raise ValueError("Invalid or duplicate package digest")
        if not re.fullmatch("[a-z][a-z0-9-]{0,62}", profile["id"]) or profile["architecture"] != "arm64":
            raise ValueError("Invalid profile id or architecture")
        if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._+-]*", profile["version"]):
            raise ValueError("Invalid profile version")
        for key in ("package", "defaultName", "defaultExecutable", "macVersion", "macBuild"):
            if not isinstance(profile[key], str) or not profile[key].strip():
                raise ValueError(f"Missing {key}")
        titles = profile.get("windowTitles", [])
        if not isinstance(titles, list) or any(not isinstance(t, str) or not t.strip() for t in titles):
            raise ValueError("windowTitles must be a list of non-empty application names")
        libraries = profile.get("hostLibraries", [])
        if (not isinstance(libraries, list) or
                any(not isinstance(lib, str) or not re.fullmatch(r"lib[A-Za-z0-9_+-]+\.dylib", lib)
                    for lib in libraries) or len(set(map(str.lower, libraries))) != len(libraries)):
            raise ValueError("Invalid or duplicate profile library name")
        files = ["profile.json", *profile["files"]]
        if any("macos/" + lib in files for lib in libraries):
            raise ValueError("Profile libraries must not also appear in files")
        if len(set(files)) != len(files) or not {"session.mjs", "macos/xpra-renderer.py"} <= set(files):
            raise ValueError("Duplicate profile files or missing entry points")
        binaries = profile["binaries"]
        if (not isinstance(binaries, list) or not binaries or
                any(not isinstance(file, str) for file in binaries) or len(set(binaries)) != len(binaries)):
            raise ValueError("Expected a non-empty list of distinct executable paths")
        for name in [*files, profile["programDir"], profile["icon"], *binaries]:
            if not all(re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.+-]*", p) for p in name.split("/")):
                raise ValueError(f"Invalid relative path {name!r}")
        target = output / f"{digest}-profile.tar.gz"
        # The profile digest is also its upgrade identity. A build timestamp
        # must not turn an unchanged profile into a new download.
        with gzip.GzipFile(target, "xb", mtime=0) as stream, tarfile.open(fileobj=stream, mode="w") as archive:
            for lib in libraries:
                source = directory / "macos" / lib
                if source.resolve() != directory.resolve() / "macos" / lib:
                    raise ValueError(f"Expected a regular profile library: {lib}")
                subprocess.run(["/usr/bin/lipo", source, "-verify_arch", "arm64"], check=True)
                subprocess.run(["/usr/bin/codesign", "--verify", "--strict", source], check=True)
                add_file(archive, source, "macos/" + lib)
            for item in sorted(files):
                source = directory / item
                if source.resolve() != directory.resolve() / item or "\0" in source.read_text():
                    raise ValueError(f"Expected a regular UTF-8 file: {item}")
                if item in native.XPRA_HOOKS:
                    pinned = xpra / native.XPRA_ADAPTER / item
                    if pinned.read_bytes() != source.read_bytes():
                        raise ValueError(f"Profile differs from the pinned Xpra hook: {item}")
                    source = pinned
                if item.endswith(".py"):
                    compile(source.read_bytes(), item, "exec")
                add_file(archive, source, item)
        with gzip.open(target, "rb") as stream:
            payload = hashlib.file_digest(stream, "sha256").hexdigest()
        index[digest] = {**describe(target), "id": profile["id"], "payload": payload}
    return index


def package_files(package):
    """Index names only. An upgrade can assemble a clean tree even after removals."""
    with subprocess.Popen(["/usr/bin/tar", "-xOf", package, "data.tar.xz"],
                          stdout=subprocess.PIPE) as payload:
        names = subprocess.check_output(["/usr/bin/tar", "-tf", "-"], stdin=payload.stdout, text=True)
        if payload.wait():
            raise RuntimeError(f"无法读取 {package.name} 的文件目录")
    return [name.removeprefix("./") for name in names.splitlines() if name not in (".", "./")]


def make_installer(work, output, archive, profiles, debian, files):
    manifest = {
        "version": VERSION, "archive": describe(archive),
        "node": native.VERSIONS["node"], "xpra": native.VERSIONS["xpra"], "debian": debian,
        "moltenVK": native.VERSIONS["moltenVK"],
    }
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    manifest["id"] = VERSION + "-" + digest[:16]
    manifest["profiles"] = profiles
    name = f"linux-app-on-hl-{VERSION}-macos-arm64"
    stage = work / name
    stage.mkdir()
    native.launcher(stage / "launcher")
    manifest["launcher"] = packages.sha256(stage / "launcher")
    (stage / "release.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (stage / "package-files.json").write_text(json.dumps(files, ensure_ascii=False, separators=(",", ":")))
    for item in ("install.zsh", "install.mjs", "runtime.mjs", "upgrade.mjs", "0.2.10.json"):
        shutil.copyfile(ROOT / "installer" / item, stage / item)
    for item in ("LICENSE", "README.md", "README.en.md", "THIRD_PARTY.md", "SECURITY.md"):
        shutil.copyfile(ROOT / item, stage / item)
    with zipfile.ZipFile(output / (name + ".zip"), "x", zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(stage.rglob("*")):
            if file.is_file():
                file.chmod(0o755 if file.name == "launcher" or file.suffix in (".zsh", ".sh") else 0o644)
                bundle.write(file, str(file.relative_to(work)))
    print("安装器固定运行版本", manifest["id"], flush=True)


def debian_inputs(selected, cache):
    locked = packages.manifest()
    inputs = []
    files = {}
    for package in selected:
        if package.suffix == ".deb" and package.name.split("_")[0] not in linux.HEADERS:
            digest, url = locked[package.name]
            inputs.append({"url": url, "sha256": digest, "size": package.stat().st_size})
            # The installer has a small explicit selection for these packages.
            if package.name.split("_")[0] not in {"base-files", "pulseaudio", "libasound2-plugins", "locales-all"}:
                files[digest] = package_files(package)
    for item in native.VERSIONS["xpra"]["packages"][1:]:
        file = packages.download(cache, Path(item["url"]).name, item["sha256"], item["url"])
        files[item["sha256"]] = package_files(file)
    return inputs, files


def build(args, work, output, cache):
    selected = packages.fetch(cache)
    runtime = work / "runtime"
    tree = native.prepare_forks(args.hl, args.xpra, work, runtime)
    profiles = package_profiles(args.profile, output, tree)
    graphics.stage(args.graphics, work / "hyper-linux", runtime)
    portal = runtime / "share" / "portal"
    portal.mkdir(parents=True)
    for name in ("session.mjs", "host.py", "guest.py", "channel.py", "documents.py",
                 "notifications.py", "notification_center.py"):
        source = ROOT / "portal" / name
        if source.suffix == ".py":
            compile(source.read_bytes(), name, "exec")
        shutil.copyfile(source, portal / name)
    linux.build_root(selected, work, tree, runtime)
    mac = native.VERSIONS["xpra"]["packages"][0]
    pkg = packages.download(cache, Path(mac["url"]).name, mac["sha256"], mac["url"])
    native.macos(runtime, pkg, work)
    archive = output / f"runtime-{VERSION}-macos-arm64.tar.xz"
    print("正在打包本项目构建的运行组件", flush=True)
    pack_runtime(runtime, archive)
    make_installer(work, output, archive, profiles, *debian_inputs(selected, cache))
    with (output / "SHA256SUMS").open("x") as sums:
        for file in sorted(output.iterdir()):
            if file.name != "SHA256SUMS":
                print(packages.sha256(file), " " + file.name, file=sums)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hl", type=Path, required=True, help="hyper-linux checkout")
    parser.add_argument("--xpra", type=Path, required=True, help="Xpra checkout")
    parser.add_argument("--graphics", type=Path, required=True, help="Pinned Venus and Metal build directory")
    parser.add_argument("--profile", type=Path, action="append", required=True,
                        help="Unpacked release profile directory (repeat for each supported package)")
    parser.add_argument("--output", type=Path, required=True, help="New directory for release assets")
    parser.add_argument("--cache", type=Path, help="Reuse verified input packages in this directory")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 14) or os.uname().machine != "arm64" or os.uname().sysname != "Darwin":
        parser.error("Use Python 3.14 on Apple Silicon macOS")
    if args.output.exists():
        parser.error("--output must be a new directory")
    os.umask(0o077)
    temp = subprocess.check_output(["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], text=True).strip()
    work = Path(tempfile.mkdtemp(prefix="laoh-build-", dir=temp)).resolve()
    output = work / "release"
    output.mkdir()
    try:
        build(args, work, output, args.cache.resolve() if args.cache else work / "downloads")
        args.output.parent.mkdir(exist_ok=True, parents=True)
        output.rename(args.output)
        print("已生成", args.output)
    finally:
        linux.run("/usr/bin/trash", work)


if __name__ == "__main__":
    main()
