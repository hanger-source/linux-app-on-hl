# SPDX-License-Identifier: Apache-2.0
"""Tie the installed app's UserNotifications delegate to its desktop channel."""
import ctypes as c
from pathlib import Path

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
            channel.send({"op": "notification", "id": number, "revision": revision,
                          "event": event.decode(), "index": index})

        self.native = native
        self.respond = respond
        self.client = native.laoh_notifications_open(respond)

    def receive(self, request):
        if request["op"] == "withdraw":
            self.native.laoh_withdraw(self.client, request["id"])
            return
        labels = (c.c_char_p * 5)(*(label.encode() for label in request["labels"]))
        self.native.laoh_notify(self.client, request["id"], request["revision"],
                                request["title"].encode(), request["body"].encode(),
                                request["quiet"], request["sound"], labels)

    def close(self):
        if self.client:
            self.native.laoh_notifications_close(self.client)
            self.client = None
