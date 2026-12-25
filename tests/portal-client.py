# SPDX-License-Identifier: Apache-2.0
"""Run inside hl, with only the application's binds and its private session bus."""
import ctypes as C
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import unquote, urlsplit

from gi.repository import Gio, GLib

BUS = Gio.bus_get_sync(Gio.BusType.SESSION, None)
PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
CHOOSER = "org.freedesktop.portal.FileChooser"
OPEN_URI = "org.freedesktop.portal.OpenURI"
REQUEST = "org.freedesktop.portal.Request"
MANAGER = "org.freedesktop.FileManager1"
NOTIFICATIONS = "org.freedesktop.Notifications"
NOTICE_PATH = "/org/freedesktop/Notifications"
NOTIFY = "org.freedesktop.portal.Notification"


def call(dest, path, interface, method, signature, args):
    return BUS.call_sync(dest, path, interface, method, GLib.Variant(signature, args),
                         None, Gio.DBusCallFlags.NONE, 5000, None).unpack()


def check_notifications():
    signals = []

    def record(bus, sender, path, interface, signal, args):
        signals.append((signal, args.unpack()))

    def expect(*expected):
        while len(signals) < len(expected):
            GLib.MainContext.default().iteration(True)
        assert signals == list(expected), signals
        signals.clear()

    def notify(title, previous=0, timeout=0):
        return call(NOTIFICATIONS, NOTICE_PATH, NOTIFICATIONS, "Notify", "(susssasa{sv}i)",
                    ("test", previous, "", title, "测试", ["default", "", "view", "查看"],
                     {"suppress-sound": GLib.Variant("b", True)}, timeout))[0]

    BUS.signal_subscribe(NOTIFICATIONS, NOTIFICATIONS, None, NOTICE_PATH, None, 0, record)
    BUS.signal_subscribe(PORTAL, NOTIFY, "ActionInvoked", PATH, None, 0, record)
    first = notify("old")
    assert notify("updated", first) == first
    expect(("ActionInvoked", (first, "view")), ("NotificationClosed", (first, 2)))
    second = notify("timeout", timeout=35)
    expect(("NotificationClosed", (second, 1)))
    third = notify("close")
    call(NOTIFICATIONS, NOTICE_PATH, NOTIFICATIONS, "CloseNotification", "(u)", (third,))
    expect(("NotificationClosed", (third, 3)))
    options = {"title": GLib.Variant("s", "portal"), "default-action": GLib.Variant("s", "open"),
               "default-action-target": GLib.Variant("(su)", ("item", 42))}
    call(PORTAL, PATH, NOTIFY, "AddNotification", "(sa{sv})", ("notice", options))
    expect(("ActionInvoked", ("notice", "open", [("item", 42)])))
    app = Gio.Application(application_id="org.example.NotificationClient")
    action = Gio.SimpleAction.new("select", GLib.VariantType.new("(su)"))
    action.connect("activate", lambda _, arg: signals.append(("select", arg.unpack())))
    app.add_action(action)
    assert app.register(None) and not app.get_is_remote()
    options["default-action"] = GLib.Variant("s", "app.select")
    call(PORTAL, PATH, NOTIFY, "AddNotification", "(sa{sv})", ("notice", options))
    expect(("select", ("item", 42)))
    call(PORTAL, PATH, NOTIFY, "AddNotification", "(sa{sv})", ("notice", {"title": GLib.Variant("s", "close")}))
    call(PORTAL, PATH, NOTIFY, "RemoveNotification", "(s)", ("notice",))


def request(interface, method, value, label, **options):
    handle = PATH + "/request/" + BUS.get_unique_name()[1:].replace(".", "_") + "/" + label
    loop = GLib.MainLoop()
    replies = []

    def response(*args):
        replies.append(args[-1].unpack())
        loop.quit()

    sub = BUS.signal_subscribe(PORTAL, REQUEST, "Response", handle, None, 0, response)
    try:
        options["handle_token"] = GLib.Variant("s", label)
        assert call(PORTAL, PATH, interface, method, "(ssa{sv})", ("", value, options)) == (handle,)
        if label == "close":
            call(PORTAL, handle, REQUEST, "Close", "()", ())
            return
        loop.run()  # The host enforces a deadline on the entire client.
        return replies[0]
    finally:
        BUS.signal_unsubscribe(sub)


def choose(label, **options):
    method = "SaveFile" if label == "save" else "OpenFile"
    reply = request(CHOOSER, method, label, label, **options)
    if label == "close":
        return
    status, results = reply
    if label == "cancel":
        assert status == 1 and not results
        return
    assert status == 0
    assert all(uri.startswith("file:///run/doc/") for uri in results["uris"])
    return [Path(unquote(urlsplit(uri).path)) for uri in results["uris"]]


def show(uris, method="ShowItems"):
    call(MANAGER, "/org/freedesktop/FileManager1", MANAGER, method, "(ass)", (uris, ""))


def gtk_open():
    # The runtime ships GTK 3 without the optional Gtk introspection data.
    gtk = C.CDLL("libgtk-3.so.0")
    assert gtk.gtk_init_check(None, None)
    gtk.gtk_file_chooser_native_new.restype = C.c_void_p
    gtk.gtk_file_chooser_native_new.argtypes = (C.c_char_p, C.c_void_p, C.c_int, C.c_char_p, C.c_char_p)
    gtk.gtk_file_chooser_get_filename.restype = C.c_char_p
    gtk.gtk_native_dialog_destroy.restype = None
    dialog = C.c_void_p(gtk.gtk_file_chooser_native_new(b"gtk", None, 0, None, None))
    try:
        assert gtk.gtk_native_dialog_run(dialog) == -3  # GTK_RESPONSE_ACCEPT
        return Path(gtk.gtk_file_chooser_get_filename(dialog).decode())
    finally:
        gtk.gtk_native_dialog_destroy(dialog)


deadline = time.monotonic() + 10
while call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
           "NameHasOwner", "(s)", (PORTAL,)) != (True,):
    if time.monotonic() > deadline:
        raise TimeoutError("FileChooser was not registered")
    time.sleep(.02)
assert call(PORTAL, PATH, "org.freedesktop.DBus.Properties", "Get", "(ss)", (CHOOSER, "version")) == (3,)
assert call(PORTAL, PATH, "org.freedesktop.DBus.Properties", "Get", "(ss)", (OPEN_URI, "version")) == (1,)
check_notifications()
assert not Path("/run/sockets/files").exists()
assert not Path("/run/doc/grants").exists()
assert request(OPEN_URI, "OpenURI", "https://example.org/中文?a=1&b=%2F#x", "browser") == (0, {})
for uri in ("file:///etc/passwd", "mailto:someone@example.org", "custom://example.org",
            "https:///missing", "http://a@b.test", "https://a.test/\nheader",
            "https://%2fpath", "http://%20", "https://example.org:65536/"):
    assert request(OPEN_URI, "OpenURI", uri, "invalid") == (2, {})
subprocess.run(["xdg-open", "http://example.org:8080/a?b=1&c=2#part"], check=True, timeout=12)
refused = "https://refused.test/private-query"
failed = subprocess.run(["xdg-open", refused], capture_output=True, timeout=12)
assert failed.returncode == 4 and refused.encode() not in failed.stderr + failed.stdout
for scheme in ("http", "https"):
    assert Gio.AppInfo.get_default_for_uri_scheme(scheme).get_id() == "io.github.laoh.Browser.desktop"
# Only a spawned handler would inherit this unusable bus address. The
# existing connection must deliver the link to the desktop service itself.
context = Gio.AppLaunchContext()
context.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/no-browser-bus")
assert Gio.AppInfo.launch_default_for_uri("https://example.org/from-gio?x=%20&y=1#part", context)
first, second = choose("multiple", multiple=GLib.Variant("b", True),
                       filters=GLib.Variant("a(sa(us))", [("Text", [(0, "*.txt")])]))
assert first.read_text() == "一" and second.read_text() == "二"
subprocess.run(["/usr/bin/python3.11", "-c", "import sys; assert open(sys.argv[1]).read() == '一'", first],
               check=True, timeout=5)
assert not (first.parent / "other").exists() and not os.access(first, os.W_OK)
with first.open() as f:
    for action in (lambda: first.write_text("changed"), lambda: os.fchmod(f.fileno(), 0o777),
                   lambda: os.close(os.open(first, os.O_RDONLY | os.O_TRUNC))):
        try:
            action()
        except OSError:
            continue
        raise AssertionError("OpenFile permitted a mutation")

output, = choose("save", current_name=GLib.Variant("s", "报告.txt"))
assert not output.exists() and os.access(output.parent, os.W_OK)
output.write_text("one")
temp = output.with_name("staged")
temp.write_text("two")
os.replace(temp, output)
assert output.read_text() == "two"

folder, = choose("directory", directory=GLib.Variant("b", True))
assert not (folder / "out").exists()
fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
try:
    assert os.stat("inside", dir_fd=fd).st_size == 5
finally:
    os.close(fd)
(folder / "added").write_text("created")
choose("cancel")
choose("close")
show([first.as_uri(), second.as_uri()])
show(["file:///home/user/example"])
show([folder.as_uri()], "ShowFolders")
print("Checking five rejected Finder requests", flush=True)
for uri in ("file:///etc/passwd", "https://invalid.test", "file:///home/user/../etc/passwd",
            "file:///home/user/out", (folder / "out").as_uri()):
    try:
        show([uri])
    except GLib.Error as error:
        assert "AccessDenied" in str(error), error
    else:
        raise AssertionError("Unexpected Finder access")
assert gtk_open() == first
BUS.close_sync(None)
