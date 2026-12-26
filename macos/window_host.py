# SPDX-License-Identifier: Apache-2.0
"""Apply the installed app identity before the profile creates Xpra windows."""

import json
import os
from pathlib import Path
import runpy


def install_window_titles(window_class, app_name, profile):
    # Match only a title that consists of the guest application's name.
    # Xpra still owns substitutions, subsequent title changes and metadata.
    names = {profile["defaultName"], profile["defaultExecutable"], Path(profile["binaries"][0]).name}
    names.update(profile.get("windowTitles", ()))
    original = window_class._get_window_title

    def window_title(window, metadata):
        title = original(window, metadata)
        if title not in names or window.is_OR() or window._metadata.intget("transient-for", 0):
            return title
        # X11 lists its preferred type first. Qt may prefix NORMAL with
        # _KDE_NET_WM_WINDOW_TYPE_OVERRIDE. DIALOG, NORMAL is still a dialog.
        kinds = window._metadata.strtupleget("window-type", ("NORMAL",))
        role = next((kind for kind in kinds if not kind.startswith("_")), None)
        return app_name if role == "NORMAL" else title

    window_class._get_window_title = window_title


if __name__ == "__main__":
    from Foundation import NSBundle
    # Xpra's entry point initializes Darwin's typelib search path.
    import xpra.scripts.run
    from xpra.client.gui.window_base import ClientWindowBase

    bundle = NSBundle.mainBundle()
    directory = Path(bundle.resourcePath()) / "profile"
    profile = json.loads((directory / "profile.json").read_text(encoding="utf-8"))
    install_window_titles(ClientWindowBase, bundle.objectForInfoDictionaryKey_("CFBundleDisplayName"), profile)
    media = None
    endpoint = os.environ.pop("LAOH_MEDIA_DIR", None)
    if endpoint:
        import ctypes
        if not profile.get("nativeMedia"):
            raise RuntimeError("适配包未声明原生音视频")
        runtime = Path(__file__).resolve().parents[1]
        media = ctypes.CDLL(str(runtime / "bin/media.dylib"))
        media.LAOHMediaStart.argtypes = [ctypes.c_char_p]
        media.LAOHMediaStop.restype = None
        if media.LAOHMediaStart(os.fsencode(endpoint)):
            raise RuntimeError("无法连接原生音视频设备")
    try:
        runpy.run_path(str(directory / "macos/xpra-renderer.py"), run_name="__main__")
    finally:
        if media:
            media.LAOHMediaStop()
