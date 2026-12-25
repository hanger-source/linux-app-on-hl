# SPDX-License-Identifier: Apache-2.0
"""Tie the installed app's UserNotifications delegate to its desktop channel."""
import ctypes as c
from pathlib import Path
import weakref

from gi.repository import GLib

Event = c.CFUNCTYPE(None, c.c_uint32, c.c_uint64, c.c_char_p, c.c_int)


class NotificationCenter:
    def __init__(self, channel):
        native = c.CDLL(str(Path(__file__).resolve().parents[2] / "bin/notifications.dylib"))
        native.laoh_notifications_open.argtypes = (Event,)
        native.laoh_notifications_open.restype = c.c_void_p
        native.laoh_notify.argtypes = (c.c_void_p, c.c_uint32, c.c_uint64, c.c_char_p, c.c_char_p,
                                       c.c_bool, c.c_bool, c.POINTER(c.c_char_p))
        native.laoh_notify.restype = None
        native.laoh_withdraw.argtypes = (c.c_void_p, c.c_uint32)
        native.laoh_withdraw.restype = None
        native.laoh_notifications_close.argtypes = (c.c_void_p,)
        native.laoh_notifications_close.restype = None

        @Event
        def respond(number, revision, event, index):
            # freedesktop notification IDs are non-zero. Window attention
            # belongs to the Mac window, with no D-Bus caller to signal.
            if number == 0:
                if self.target and revision == self.revision and event != b"accepted":
                    target, self.target = self.target, None
                    if event == b"action":
                        GLib.idle_add(self._present, target)
                return
            channel.send({"op": "notification", "id": number, "revision": revision,
                          "event": event.decode(), "index": index})

        self.native = native
        self.respond = respond
        self.target = None
        self.revision = 1 << 63
        self.restore_attention = None
        self.client = native.laoh_notifications_open(respond)

    def watch_windows(self, text):
        """Opt into presenting X11 demands-attention for this app's windows."""
        from Foundation import NSBundle
        from xpra.client.gtk3.window.base import GTKClientWindowBase

        title = NSBundle.mainBundle().objectForInfoDictionaryKey_("CFBundleDisplayName")
        original = GTKClientWindowBase.set_attention_requested

        def attention(window, requested):
            previous = window._attention_requested
            original(window, requested)
            # Xpra filters out popups and trays, and clears the flag when
            # the window gains focus or is destroyed. Honor those transitions.
            if window._attention_requested == previous:
                return
            if requested:
                self.target = weakref.ref(window)
                self.revision += 1
                self.native.laoh_notify(self.client, 0, self.revision, str(title).encode(),
                                        text.encode(), False, True, (c.c_char_p * 1)())
            elif self.target and self.target() is window:
                self.target = None
                self.native.laoh_withdraw(self.client, 0)

        def restore():
            if GTKClientWindowBase.set_attention_requested is attention:
                GTKClientWindowBase.set_attention_requested = original

        self.restore_attention = restore
        GTKClientWindowBase.set_attention_requested = attention

    def _present(self, target):
        from xpra.platform.darwin.gui import activate_window
        window = target()
        if self.client and window and window.get_realized():
            window.deiconify()
            window.present()
            activate_window(window)
        return False

    def receive(self, request):
        if request["op"] == "withdraw":
            self.native.laoh_withdraw(self.client, request["id"])
            return
        labels = (c.c_char_p * 5)(*(label.encode() for label in request["labels"]))
        self.native.laoh_notify(self.client, request["id"], request["revision"],
                                request["title"].encode(), request["body"].encode(),
                                request["quiet"], request["sound"], labels)

    def close(self):
        if self.restore_attention:
            self.restore_attention()
            self.restore_attention = None
        self.target = None
        if self.client:
            self.native.laoh_notifications_close(self.client)
            self.client = None
