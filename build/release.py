#!/usr/bin/env python3.14
"""Build release candidates locally. This program never publishes to GitHub."""

import argparse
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
    # Use relative Linux links, including Debian's absolute fonts and
    # Python links. A link in the extracted tree must stay inside its root.
    inodes = {}
    with tarfile.open(output, "x:xz", preset=4) as archive:
        for file in sorted(runtime.rglob("*")):
            name = str(file.relative_to(runtime))
            if file.is_symlink():
                anchor = runtime / "root"
                target = file.readlink()
                if target.is_absolute():
                    target = anchor / target.relative_to("/")
                else:
                    target = Path(os.path.normpath(file.parent / target))
                if not file.is_relative_to(anchor) or not target.is_relative_to(anchor):
                    raise ValueError(f"链接超出 Linux 根目录 {name}")
                link = tarfile.TarInfo(name)
                link.type = tarfile.SYMTYPE
                link.linkname = os.path.relpath(target, file.parent)
                link.mode = 0o777
                archive.addfile(link)
            elif file.is_dir():
                directory = tarfile.TarInfo(name)
                directory.type = tarfile.DIRTYPE
                directory.mode = 0o755
                archive.addfile(directory)
            else:
                # Mesa exposes many driver names for a single shared object.
                stat = file.stat()
                key = (stat.st_dev, stat.st_ino)
                if stat.st_nlink > 1 and key in inodes:
                    link = tarfile.TarInfo(name)
                    link.type = tarfile.LNKTYPE
                    link.linkname = inodes[key]
                    link.mode = 0o755 if os.access(file, os.X_OK) else 0o644
                    archive.addfile(link)
                else:
                    add_file(archive, file, name)
                    if stat.st_nlink > 1:
                        inodes[key] = name


def package_profiles(directories, output):
    # Keep the adapters out of the CLI and the shared runtime. Only the
    # package digest and the verified download descriptor travel in the CLI.
    index = {}
    for directory in directories:
        meta = directory / "profile.json"
        profile = json.loads(meta.read_text())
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
        files = ["profile.json", *profile["files"]]
        if len(set(files)) != len(files) or not {"session.mjs", "macos/xpra-renderer.py"} <= set(files):
            raise ValueError("Duplicate profile files or missing entry points")
        if not profile["binaries"]:
            raise ValueError("No program entry point")
        for name in [*files, profile["programDir"], profile["icon"], *profile["binaries"]]:
            if not all(re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.+-]*", p) for p in name.split("/")):
                raise ValueError(f"Invalid relative path {name!r}")
        target = output / "{id}-{version}-{architecture}-profile.tar.gz".format(**profile)
        with tarfile.open(target, "x:gz") as archive:
            for item in sorted(files):
                source = directory / item
                if source.resolve() != directory.resolve() / item or "\0" in source.read_text():
                    raise ValueError(f"Expected a regular UTF-8 file: {item}")
                add_file(archive, source, item)
        index[digest] = describe(target)
    return index


def make_installer(work, output, archive, profiles):
    manifest = {
        "version": VERSION, "archive": describe(archive),
        "node": native.VERSIONS["node"], "xpra": native.VERSIONS["xpra"],
    }
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    manifest["id"] = VERSION + "-" + digest[:16]
    manifest["profiles"] = profiles
    name = f"linux-app-on-hl-{VERSION}-macos-arm64"
    stage = work / name
    stage.mkdir()
    native.launcher(stage / "launcher", manifest["id"])
    (stage / "release.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for item in ("install.zsh", "install.mjs", "runtime.mjs"):
        shutil.copyfile(ROOT / "installer" / item, stage / item)
    for item in ("LICENSE", "README.md", "README.en.md", "THIRD_PARTY.md", "SECURITY.md"):
        shutil.copyfile(ROOT / item, stage / item)
    with zipfile.ZipFile(output / (name + ".zip"), "x", zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(stage.rglob("*")):
            if file.is_file():
                file.chmod(0o755 if file.name == "launcher" or file.suffix in (".zsh", ".sh") else 0o644)
                bundle.write(file, str(file.relative_to(work)))
    print("安装器固定运行版本", manifest["id"], flush=True)


def source_archives(hl, xpra, cache, work, output):
    print("正在核对 Debian 对应源码", flush=True)
    files = packages.fetch(cache / "sources", "sources")
    with tarfile.open(output / f"debian-{VERSION}-sources.tar", "x") as archive:
        for file in files:
            add_file(archive, file, "debian/" + file.name)
        add_file(archive, ROOT / "build/sources.sha256", "debian/sources.sha256")
    with tarfile.open(output / f"components-{VERSION}-sources.tar.gz", "x:gz") as archive:
        for name, repo in (("hyper-linux", hl), ("xpra", xpra)):
            ref = native.VERSIONS[name]["commit"]
            archive_file = work / (name + ".tar")
            linux.run("git", "-C", repo, "archive", "--prefix=" + name + "/", "-o", archive_file, ref)
            add_file(archive, archive_file, name + "-" + ref + ".tar")
        dummy = next(n for n in packages.manifest() if n.endswith(".orig.tar.gz"))
        driver = packages.download(cache, dummy, *packages.manifest()[dummy])
        add_file(archive, driver, driver.name)
        add_file(archive, ROOT / "versions.json", "versions.json")


def build(args, work, output, cache):
    profiles = package_profiles(args.profile, output)
    selected = packages.fetch(cache)
    runtime = work / "runtime"
    tree = native.prepare_forks(args.hl, args.xpra, work, runtime)
    linux.build_root(selected, work, tree, runtime)
    mac = native.VERSIONS["xpra"]["packages"][0]
    pkg = packages.download(cache, Path(mac["url"]).name, mac["sha256"], mac["url"])
    native.macos(runtime, pkg, work)
    archive = output / f"runtime-{VERSION}-macos-arm64.tar.xz"
    print("正在压缩共享运行环境", flush=True)
    pack_runtime(runtime, archive)
    make_installer(work, output, archive, profiles)
    if args.sources:
        source_archives(args.hl, args.xpra, cache, work, output)
    with (output / "SHA256SUMS").open("x") as sums:
        for file in sorted(output.iterdir()):
            if file.name != "SHA256SUMS":
                print(packages.sha256(file), " " + file.name, file=sums)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hl", type=Path, required=True, help="hyper-linux checkout")
    parser.add_argument("--xpra", type=Path, required=True, help="Xpra checkout")
    parser.add_argument("--profile", type=Path, action="append", required=True,
                        help="Unpacked release profile directory (repeat for each supported package)")
    parser.add_argument("--output", type=Path, required=True, help="New directory for release assets")
    parser.add_argument("--cache", type=Path, help="Reuse verified input packages in this directory")
    parser.add_argument("--sources", action="store_true", help="Include corresponding sources for distribution")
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
