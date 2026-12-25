# SPDX-License-Identifier: Apache-2.0
"""Run with the packaged Mac Python. Use real Linux GTK, D-Bus, hl and AppKit
configuration, but supply the selection and record Finder and browser calls offscreen."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import time

from AppKit import NSApplication, NSApplicationActivationPolicyProhibited
from Foundation import NSURL
from gi.repository import GLib

from portal import host
from portal.documents import Documents

runtime, work = map(Path, sys.argv[1:])
session = work / "s"
root = runtime / "root"
bus = "unix:path=/run/ime/bus"
features = ["open", "save", "directory", "reveal", "browser", "notifications"]
NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyProhibited)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start(program, *args, binds=(), env=None, client=False):
    sources = [(root, "/:ro"), (session / "tmp", "/tmp"), (session / "shm", "/dev/shm"),
               (session / "home", "/home/user"), (session / "id", "/etc/machine-id:ro")]
    if client:
        sources.extend([(session / "run/ime", "/run/ime:ro"),
                        (session / "run/authority", "/run/authority:ro"),
                        (session / "docs", "/run/doc:portal")])
    else:
        sources.append((session / "run", "/run"))
    cmd = [runtime / "bin/hl", "--sysroot", root, "--isolated"]
    for src, dest in [*sources, *binds]:
        cmd.extend(["--bind", f"{src}:{dest}"])
    process = subprocess.Popen([*cmd, "--guest-home", "/home/user", "--guest-cwd",
                                "/home/user", root / program, *args], env={
        "PATH": "/usr/bin:/bin", "HOME": "/home/user", "USER": "user", "LOGNAME": "user",
        "LANG": "C", "HL_GUEST_LANG": "C", "TMPDIR": str(session), "TMP": "/tmp",
        "HL_SKIP_TRAP_MEMORY": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
        "LD_LIBRARY_PATH": "/lib/aarch64-linux-gnu:/usr/lib/aarch64-linux-gnu",
        "DISPLAY": ":100", "XAUTHORITY": "/run/authority", "XDG_RUNTIME_DIR": "/tmp/user-runtime",
        "DBUS_SESSION_BUS_ADDRESS": bus, "LIBGL_ALWAYS_SOFTWARE": "1", **(env or {}),
    })
    cleanup.callback(stop, process)
    return process


def wait_socket(process, path):
    deadline = time.monotonic() + 15
    while not (session / path).is_socket():
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"Socket {path} unavailable, exit {process.poll()}")
        time.sleep(.02)


for name in ("home", "tmp/.X11-unix", "tmp/user-runtime", "run/ime", "run/sockets", "run/xkb",
             "shm", "docs/view", "docs/grants"):
    (session / name).mkdir(parents=True, mode=0o700)
(session / "id").write_text(os.urandom(16).hex() + "\n")
(session / "run/bus.conf").write_text(f"""<busconfig>
  <type>session</type><listen>{bus}</listen><auth>EXTERNAL</auth>
  <policy context="default"><allow send_destination="*"/><allow receive_sender="*"/>
    <allow own="*"/></policy></busconfig>""")
fields = (b"", b"100", b"MIT-MAGIC-COOKIE-1", os.urandom(16))
(session / "run/authority").write_bytes(
    b"\xff\xff" + b"".join(len(v).to_bytes(2, "big") + v for v in fields))
(session / "run/loop.py").write_text("from gi.repository import GLib\nGLib.MainLoop().run()\n")

base = work / "mac"
first, second, other = base / "中文 & %.txt", base / "café.txt", base / "other"
output, folder = base / "报告.txt", base / "folder"
folder.mkdir(parents=True)
example = session / "home/example"
for path, text in [(first, "一"), (second, "二"), (other, "private"), (example, "data"),
                   (folder / "inside", "inner")]:
    path.write_text(text)
(folder / "out").symlink_to(other)
(session / "home/out").symlink_to(other)
events = []
links = []
native = host.make_panel


class Selection:
    def __init__(self, request):
        self.label = request["title"]
        panel = native(request)
        if self.label == "multiple":
            assert panel.allowsMultipleSelection() and panel.canChooseFiles()
            assert not panel.canChooseDirectories() and len(panel.allowedContentTypes()) == 1
        elif self.label == "directory":
            assert panel.canChooseDirectories() and not panel.canChooseFiles()
        elif self.label == "save":
            assert panel.nameFieldStringValue() == output.name

    def beginWithCompletionHandler_(self, done):
        if self.label != "close":
            GLib.idle_add(done, 0 if self.label == "cancel" else 1)

    def cancel_(self, sender):
        events.append("closed")

    def URLs(self):
        files = {"gtk": [first], "multiple": [first, second], "directory": [folder]}[self.label]
        return [NSURL.fileURLWithPath_(str(p)) for p in files]

    def URL(self):
        return NSURL.fileURLWithPath_(str(output))


def record_browser(url):
    links.append(str(url.absoluteString()))
    return url.host() != "refused.test"


class Notifications:
    """Supply the system's asynchronous events without requesting permission."""
    def __init__(self, channel):
        self.channel = channel
        self.first = None

    def receive(self, request):
        if request["op"] == "withdraw":
            withdrawals.append(request["id"])
            return
        reply = {"op": "notification", "id": request["id"], "revision": request["revision"]}
        if request["title"] == "old":
            self.first = reply
            return
        if request["title"] == "updated":
            assert self.first["id"] == reply["id"]
            assert request["labels"] == ["查看"] and not request["sound"]
            self.channel.send(dict(self.first, event="dismissed"))
            self.channel.send(dict(reply, event="action", index=0))
        elif request["title"] == "portal":
            self.channel.send(dict(reply, event="action", index=-1))
        else:
            self.channel.send(dict(reply, event="accepted"))

    def close(self):
        pass


withdrawals = []
host.NotificationCenter = Notifications
host.open_browser = record_browser
host.make_panel = Selection
host.reveal = lambda paths, folders: events.append((paths, folders))
with ExitStack() as cleanup:
    daemon = start("usr/bin/dbus-daemon", "--config-file=/run/bus.conf", "--nofork", "--nopidfile")
    wait_socket(daemon, "run/ime/bus")
    xorg = start("usr/lib/xorg/Xorg", ":100", "-noreset", "-nolisten", "tcp", "-auth",
                 "/run/authority", binds=[(session / "run/xkb", "/var/lib/xkb")])
    service = start("usr/bin/python3.11", "-m", "portal.guest", "/run/loop.py",
                    binds=[(runtime / "share", "/opt/laoh:ro")], env={
                        "PYTHONPATH": "/opt/laoh", "LAOH_PORTAL_BUS": bus,
                        "LAOH_PORTAL_SOCKET": "/run/sockets/files",
                        "LAOH_PORTAL_FEATURES": ",".join(features)})
    wait_socket(xorg, "tmp/.X11-unix/X100")
    wait_socket(service, "run/sockets/files")
    docs = Documents(session / "docs", session / "home")
    channel = host.FilePortal(session / "run/sockets/files", docs, features)
    cleanup.callback(channel.close)
    client = start("usr/bin/python3.11", "/test.py", client=True,
                   binds=[(Path(__file__).with_name("portal-client.py"), "/test.py:ro")],
                   env={"GDK_BACKEND": "x11", "GTK_USE_PORTAL": "1",
                        "NO_AT_BRIDGE": "1", "GSETTINGS_BACKEND": "memory"})
    context = GLib.MainContext.default()
    deadline = time.monotonic() + 35
    while client.poll() is None or (client.returncode == 0 and len(links) < 4):
        if time.monotonic() > deadline:
            raise TimeoutError("Desktop request timed out")
        if context.pending():
            context.iteration(False)
        else:
            time.sleep(.004)
    assert client.returncode == 0, client.returncode
    assert len(set(withdrawals)) == 3, withdrawals
    assert links == ["https://example.org/%E4%B8%AD%E6%96%87?a=1&b=%2F#x",
                     "http://example.org:8080/a?b=1&c=2#part", "https://refused.test/private-query",
                     "https://example.org/from-gio?x=%20&y=1#part"], links
    assert events == ["closed", ([first.resolve(), second.resolve()], False),
                      ([example.resolve()], False), ([folder.resolve()], True)], events
    assert first.read_text() == "一" and other.read_text() == "private"
    assert output.read_text() == "two" and (folder / "added").read_text() == "created"
print("GTK, documents, Finder, OpenURI, browser and notification routing passed offscreen.")
