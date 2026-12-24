# SPDX-License-Identifier: Apache-2.0
"""Run with the installed Xpra client against a renamed bundle."""
from pathlib import Path
import sys
from types import SimpleNamespace

from Foundation import NSBundle
import xpra.scripts.run
from xpra.client.gui.window_base import ClientWindowBase
from xpra.util.objects import typedict
from window_host import install_window_titles


bundle = NSBundle.bundleWithPath_(str(Path(sys.argv[1]).resolve()))
label = bundle.objectForInfoDictionaryKey_("CFBundleDisplayName")
profile = dict(defaultName="Writer", defaultExecutable="writer", binaries=["bin/writer"],
               windowTitles=["文稿"])
install_window_titles(ClientWindowBase, label, profile)
remote = SimpleNamespace(_remote_hostname="localhost", _remote_display=":100")
client = SimpleNamespace(title="@title@", get_subsystem=lambda _: remote)


class Window(ClientWindowBase):
    def __init__(self):
        self._client = client
        self._override_redirect = False
        self._metadata = typedict()
        self.wid = 1

    def change(self, title, kinds, parent=0):
        update = typedict({"title": title, "window-type": kinds, "transient-for": parent})
        self._metadata.update(update)
        return self._get_window_title(update)


window = Window()
qt = ("_KDE_NET_WM_WINDOW_TYPE_OVERRIDE", "NORMAL")
assert window.change("文稿", qt) == label
assert window.change("示例.txt - Writer", qt) == "示例.txt - Writer"
assert window.change("Writer", ("NORMAL",)) == label
assert window.change("文稿", ("DIALOG", "NORMAL")) == "文稿"
assert window.change("Writer", qt, parent=2) == "Writer"
window._override_redirect = True
assert window.change("Writer", qt) == "Writer"
print("窗口应用名、文档标题和对话框检查通过。")
