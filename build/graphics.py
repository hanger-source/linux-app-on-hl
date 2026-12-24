"""Build the pinned Venus bridge and package only project-built graphics objects."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

import compile as native
from linux import run


def build(hl, sources, sysroot, output):
    output.mkdir(mode=0o700)
    tree = output / "hl-src"
    native.git_tree(hl, native.VERSIONS["hyper-linux"]["commit"], tree, "tools/venus")
    tools = tree / "tools/venus"
    # The protocol generator installs headers. Use a private development sysroot.
    run(sys.executable, "-B", tools / "build.py", sources / "virglrenderer",
        sources / "mesa-upstream", sources / "venus-protocol", sysroot, output / "venus")
    env = dict(os.environ, VULKAN_HEADERS=str(sources / "Vulkan-Headers/include"))
    run("zsh", tools / "surface/build.zsh", output / "venus", sysroot, output / "surface", env=env)


def stage(output, tree, runtime):
    for src in (tree / "tools/venus").rglob("*"):
        if src.is_file() and src.read_bytes() != (output / "hl-src" / src.relative_to(tree)).read_bytes():
            raise ValueError(f"Graphics build uses a different version of {src.relative_to(tree)}")
    files = {
        "surface/hl-gpu": "bin/hl-gpu",
        "surface/display.dylib": "Frameworks/libHLSurface.dylib",
        "surface/layer.json": "hl-surface/layer.json",
        "surface/layer.so": "hl-surface/layer.so",
        "surface/pack.so": "hl-surface/pack.so",
        "venus/bin/guest/virtio_icd.json": "hl-vulkan/virtio_icd.json",
        "venus/bin/guest/libvulkan_virtio.so": "hl-vulkan/libvulkan_virtio.so",
        "venus/bin/guest/mesa-license.rst": "licenses/mesa-license.rst",
        "venus/bin/COPYING": "licenses/virglrenderer.txt",
    }
    for name, dest in files.items():
        src = output / name
        target = runtime / dest
        if not src.is_file() or src.is_symlink():
            raise ValueError(f"Invalid graphics input {src}")
        data = src.read_bytes()
        if b"/Users/" in data or b"/var/folders/" in data:
            raise ValueError(f"Local build path in graphics input {src.name}")
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if dest.startswith(("bin/", "Frameworks/")) else 0o644)

    # Relocate our worker at build time. End users do not need Homebrew or Xcode.
    worker = runtime / "bin/hl-gpu"
    libraries = {"libMoltenVK.dylib", "libepoxy.0.dylib"}
    edits = []
    for line in subprocess.check_output(["otool", "-L", worker], text=True).splitlines()[1:]:
        dependency = line.strip().split(" (compatibility", 1)[0]
        if dependency.startswith(("/usr/lib/", "/System/Library/")):
            continue
        name = Path(dependency).name
        if name not in libraries:
            raise ValueError(f"Unexpected GPU dependency {dependency}")
        libraries.remove(name)
        edits.extend(["-change", dependency, "@loader_path/../Frameworks/" + name])
    if libraries:
        raise ValueError(f"Missing GPU dependencies {libraries}")
    # Meson adds the build machine's library search paths. All dependencies
    # above are now absolute system paths or relative to the installed worker.
    commands = subprocess.check_output(["otool", "-l", worker], text=True)
    for path in re.findall(r"cmd LC_RPATH\s+cmdsize \d+\s+path (.+?) \(offset \d+\)", commands):
        edits.extend(["-delete_rpath", path])
    run("xcrun", "install_name_tool", *edits, worker)
    native.sign(worker)
    run("/usr/bin/codesign", "--verify", "--strict", runtime / "Frameworks/libHLSurface.dylib")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("hl", "sources", "sysroot", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    build(args.hl.resolve(), args.sources.resolve(), args.sysroot.resolve(), args.output.resolve())
