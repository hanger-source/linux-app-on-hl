# SPDX-License-Identifier: Apache-2.0
"""Mac desktop services for one local application."""
import os
from pathlib import Path
import re
import socket

import objc
from AppKit import (NSApplication, NSModalResponseOK, NSOpenPanel, NSSavePanel,
                    NSWorkspace)
from Foundation import NSURL

from .channel import Channel
from .documents import Documents
from .notification_center import NotificationCenter


def content_types(filters):
    # FileChooser filters are hints. Keep the native "all files" choice
    # available when the caller supplied a wildcard or a non-extension glob.
    types = []
    ut = objc.lookUpClass("UTType")
    for _, patterns in filters:
        for kind, pattern in patterns:
            if kind == 1:
                mime = {"image/*": "public.image", "audio/*": "public.audio",
                        "video/*": "public.movie", "text/*": "public.text"}.get(pattern)
                value = ut.typeWithIdentifier_(mime) if mime else ut.typeWithMIMEType_(pattern)
            else:
                match = re.fullmatch(r"\*\.([\w+-]{1,32})", pattern)
                if not match:
                    return []
                value = ut.typeWithFilenameExtension_(match[1].lower())
            if not value:
                return []
            if value not in types:
                types.append(value)
    return types


def make_panel(request):
    op = request["op"]
    if op == "save":
        panel = NSSavePanel.savePanel()
        name = Path(request["name"]).name
        if name not in ("", ".", "..") and not any(ord(ch) < 32 for ch in name):
            panel.setNameFieldStringValue_(name)
        panel.setCanCreateDirectories_(True)
        panel.setMessage_("允许此应用在本次会话中写入选定的文件。")
    else:
        panel = NSOpenPanel.openPanel()
        folder = op == "directory"
        panel.setCanChooseDirectories_(folder)
        panel.setCanChooseFiles_(not folder)
        panel.setCanCreateDirectories_(folder)
        panel.setAllowsMultipleSelection_(bool(request["multiple"]))
        panel.setResolvesAliases_(True)
        if folder:
            panel.setMessage_("允许此应用在本次会话中读写所选文件夹及其内容。")
            panel.setPrompt_("允许读写")
        else:
            panel.setMessage_("仅允许此应用在本次会话中读取选中的文件。")
    if op != "directory":
        filters = request["filters"]
        if request["current"] and not filters:
            filters = [request["current"]]
        types = content_types(filters)
        if types:
            panel.setAllowedContentTypes_(types)
            panel.setAllowsOtherFileTypes_(True)
    title = request["title"]
    if title and len(title) <= 120 and title.isprintable():
        panel.setTitle_(title)
    return panel


def parent_window(parent):
    # The X11 parent is an XID, not an Xpra window number.
    if parent.startswith("x11:"):
        from xpra.platform.darwin.gui import VIEW_TO_WINDOW
        from xpra.platform.darwin.window_stacking import get_nswindow
        xid = int(parent[4:], 16)
        for window in list(VIEW_TO_WINDOW.values()):
            if window._metadata.intget("xid", 0) == xid and window.get_mapped():
                return get_nswindow(window)
        return None
    return NSApplication.sharedApplication().keyWindow()


def reveal(paths, folders):
    workspace = NSWorkspace.sharedWorkspace()
    if folders:
        if not all(item.is_dir() for item in paths):
            raise NotADirectoryError
        for path in paths:
            if not workspace.selectFile_inFileViewerRootedAtPath_(None, str(path)):
                raise OSError("Finder unavailable")
    else:
        workspace.activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(p)) for p in paths])


def web_url(uri):
    # Validate the URL object that Launch Services will actually receive.
    if (not isinstance(uri, str) or not uri.isprintable() or "\\" in uri
            or any(c.isspace() for c in uri) or not re.match(r"https?://", uri, re.I | re.ASCII)):
        raise ValueError
    url = NSURL.URLWithString_(uri)
    if not url or url.user() is not None or url.password() is not None:
        raise ValueError
    # NSURL decodes escapes in host(), including embedded separators.
    host, port = url.host(), url.port()
    if (not host or not host.isprintable() or re.search(r"[\s/\\@?#%]", host)
            or (port is not None and not 1 <= port <= 65535)):
        raise ValueError
    return url


def open_browser(url):
    return NSWorkspace.sharedWorkspace().openURL_(url)


class FilePortal:
    def __init__(self, endpoint, documents, features, *, check=False):
        self.documents = documents
        self.features = frozenset(features)
        self.current = None
        self.notifications = None
        self.check = check
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.connect(str(endpoint))
            self.channel = Channel(sock, self.receive, self.disconnected)
        except Exception:
            sock.close()
            raise

    def disconnected(self):
        if self.notifications:
            self.notifications.close()
            self.notifications = None
        self.cancel()

    def cancel(self):
        if self.current:
            _, panel = self.current
            self.current = None
            panel.cancel_(None)

    def close(self):
        self.channel.close()

    def receive(self, request):
        op = request["op"]
        if op == "hello":
            if frozenset(request["features"]) != self.features:
                raise ValueError("Mismatched desktop features")
            self.channel.send({"op": "ready"})
            return
        key = request["id"]
        if op in ("notify", "withdraw") and "notifications" in self.features:
            if self.check:
                if op == "notify":
                    self.channel.send({"op": "notification", "id": key, "revision": request["revision"],
                                       "event": "failed"})
                return
            if self.notifications is None:
                self.notifications = NotificationCenter(self.channel)
            self.notifications.receive(request)
            return
        if self.check:
            self.channel.send({"id": key, "status": 2})
            return
        if op == "close":
            if self.current and self.current[0] == key:
                self.cancel()
            return
        try:
            if op == "browser" and op in self.features:
                opened = open_browser(web_url(request["uri"]))
                self.channel.send({"id": key, "status": 0 if opened else 2})
                return
            if op in ("ShowItems", "ShowFolders") and "reveal" in self.features:
                paths = [self.documents.host(uri) for uri in request["uris"]]
                reveal(paths, op == "ShowFolders")
                self.channel.send({"id": key, "status": 0})
                return
            if self.current or op not in self.features or op not in ("open", "save", "directory"):
                raise PermissionError
            panel = make_panel(request)
            parent = parent_window(request["parent"])
            self.current = (key, panel)

            def finished(response):
                if not self.current or self.current[0] != key:
                    return
                self.current = None
                if response != NSModalResponseOK:
                    self.channel.send({"id": key, "status": 1})
                    return
                try:
                    urls = [panel.URL()] if op == "save" else panel.URLs()
                    if not all(url and url.isFileURL() for url in urls):
                        raise ValueError
                    mode = {"open": "r", "directory": "D", "save": "w"}[op]
                    uris = self.documents.grant([str(url.path()) for url in urls], mode)
                    self.channel.send({"id": key, "status": 0, "uris": uris})
                except Exception as exc:
                    self._failure(key, exc)

            if parent and parent.isVisible() and not parent.attachedSheet():
                panel.beginSheetModalForWindow_completionHandler_(parent, finished)
            else:
                panel.beginWithCompletionHandler_(finished)
        except Exception as exc:
            if self.current and self.current[0] == key:
                self.current = None
            self._failure(key, exc)

    def _failure(self, key, error):
        # URLs, paths, titles and suggested filenames stay out of diagnostics.
        print("Desktop request failed", type(error).__name__, flush=True)
        self.channel.send({"id": key, "status": 2})


def connect(*, window_attention=""):
    features = os.environ.pop("LAOH_PORTAL_FEATURES").split(",")
    documents = None
    if set(features) - {"browser", "notifications"}:
        documents = Documents(os.environ.pop("LAOH_DOCUMENTS"), os.environ.pop("LAOH_GUEST_HOME"))
    portal = FilePortal(os.environ.pop("LAOH_PORTAL_SOCKET"), documents, features,
                        check=os.environ.pop("LAOH_PORTAL_CHECK") == "1")
    if window_attention and "notifications" in features and not portal.check:
        portal.notifications = NotificationCenter(portal.channel)
        portal.notifications.watch_windows(window_attention)
    return portal
