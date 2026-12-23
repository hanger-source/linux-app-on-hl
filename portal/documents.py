# SPDX-License-Identifier: Apache-2.0
"""Translate only user-approved selections and the profile's guest home."""
import fcntl
import os
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit


def disk_path(path):
    # NSURL may provide decomposed Unicode even when APFS stores the name
    # in composed form. Use the kernel's spelling, as hl does with realpath.
    fd = os.open(path, os.O_EVTONLY | os.O_NOFOLLOW_ANY)
    try:
        raw = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
        return Path(os.fsdecode(raw.split(b"\0", 1)[0]))
    finally:
        os.close(fd)


class Documents:
    def __init__(self, root, home):
        self.root = disk_path(Path(root).resolve(strict=True))
        # The guest creates its home after the display attaches.
        self.home = disk_path(Path(home).parent.resolve(strict=True)) / Path(home).name
        self.items = {}
        self.index = {}
        for directory in (self.root, self.root / "view", self.root / "grants"):
            if (directory.is_symlink() or not directory.is_dir() or
                    directory.stat().st_uid != os.geteuid() or directory.stat().st_mode & 0o077):
                raise PermissionError("The session needs a private document directory")

    def grant(self, paths, mode):
        """Publish the complete selection before returning file URIs to the guest."""
        if mode not in ("r", "w", "d", "D") or not 1 <= len(paths) <= 128:
            raise ValueError("Invalid selection")
        targets = []
        for path in paths:
            source = Path(path)
            if not source.is_absolute() or source.is_symlink():
                raise PermissionError("Expected an absolute selection")
            if mode == "w" and not source.exists():
                target = disk_path(source.parent.resolve(strict=True)) / source.name
            else:
                target = disk_path(source.resolve(strict=True))
                if not (target.is_dir() if mode in ("d", "D") else target.is_file()):
                    raise ValueError("Unexpected selection type")
            if (target.name in ("", ".", "..") or len(os.fsencode(target)) >= 1024
                    or self.root.is_relative_to(target) or target.is_relative_to(self.root.parent)):
                raise PermissionError("Invalid selection")
            targets.append(target)

        if len(self.items) + len({p for p in targets if (p, mode) not in self.index}) > 4096:
            raise ValueError("Too many documents in this session")
        uris = []
        for target in targets:
            key = target, mode
            guest = self.index.get(key)
            if guest is None:
                token = os.urandom(16).hex()
                slot = self.root / "view" / token
                slot.mkdir(mode=0o700)
                # Directory listings see the selected basename only. hl resolves
                # the actual content through the private record outside the bind.
                if mode in ("d", "D"):
                    (slot / target.name).mkdir(mode=0o700)
                else:
                    (slot / target.name).touch(mode=0o600, exist_ok=False)
                record = self.root / "grants" / token
                with os.fdopen(os.open(record, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
                    out.write(mode.encode("ascii") + os.fsencode(target))
                guest = PurePosixPath("/run/doc", token, target.name)
                self.items[token] = (guest, target, mode)
                self.index[key] = guest
            uris.append(guest.as_uri())
        return uris

    def host(self, uri):
        """Resolve a local file URI for Finder without accepting host paths."""
        location = urlsplit(uri)
        if (location.scheme != "file" or location.netloc not in ("", "localhost")
                or location.query or location.fragment):
            raise ValueError("Expected a local file URI")
        path = PurePosixPath(unquote(location.path, errors="strict"))
        if not path.is_absolute() or ".." in path.parts:
            raise PermissionError("Path outside the application")
        if path.is_relative_to("/home/user"):
            guest, root = PurePosixPath("/home/user"), self.home
        elif path.is_relative_to("/run/doc") and len(path.parts) >= 5:
            guest, root, mode = self.items[path.parts[3]]
            if mode in ("r", "w") and path != guest:
                raise PermissionError("Not a directory")
        else:
            raise PermissionError("Path outside the application")
        # The prefix was canonicalized by the host. Finder requests from
        # Linux cannot introduce a link in the prefix or any descendant.
        target = disk_path(root / path.relative_to(guest))
        if not target.is_relative_to(root):
            raise PermissionError("Path outside the application")
        return target
