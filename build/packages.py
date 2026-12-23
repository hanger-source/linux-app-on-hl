"""Fetch the pinned vendor packages. Never invoke a package installer."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import file_digest
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def manifest(lock="packages"):
    files = {}
    for line in Path(__file__).with_name(lock + ".sha256").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        digest, url = line.split()
        name = Path(urlsplit(url).path).name
        if (not re.fullmatch(r"[a-f0-9]{64}", digest) or not url.startswith("https://")
                or not re.fullmatch(r"[\w.+~-]+\.(deb|pkg|gz|xz|dsc|asc|bz2)", name) or name in files):
            raise ValueError(f"无效或重复的安装包记录 {name}")
        files[name] = (digest, url)
    return files


def download(directory, name, digest, url):
    package = directory / name
    if package.is_symlink():
        raise ValueError(f"缓存文件不能是链接 {name}")
    if not package.exists():
        partial = directory / (name + ".part")
        if partial.is_symlink():
            raise ValueError(f"下载目标不能是链接 {name}")
        subprocess.run([
            "/usr/bin/curl", "-q", "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "20",
            "--speed-limit", "1024", "--speed-time", "60", "--retry", "3",
            "--output", partial, url,
        ], check=True)
        if sha256(partial) != digest:
            raise ValueError(f"下载校验失败 {name}")
        partial.replace(package)
    elif not package.is_file() or sha256(package) != digest:
        raise ValueError(f"缓存校验失败 {name}")
    return package


def fetch(directory, lock="packages"):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = manifest(lock)
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = {pool.submit(download, directory, name, *args): name for name, args in files.items()}
        errors = []
        for number, job in enumerate(as_completed(jobs), 1):
            try:
                job.result()
            except Exception as exc:
                print(f"下载失败 {jobs[job]}  {exc}", flush=True)
                errors.append(jobs[job])
            if number % 20 == 0 or number == len(files):
                print(f"依赖下载与校验进度 {number}/{len(files)}", flush=True)
        if errors:
            raise RuntimeError(f"以下文件未通过校验 {' '.join(errors)}")
    return [directory / name for name in files]
