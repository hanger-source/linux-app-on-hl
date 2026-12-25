# SPDX-License-Identifier: Apache-2.0
"""Linux desktop notifications. Only presentation data crosses to the Mac."""
from dataclasses import dataclass
import re

from gi.repository import Gio, GLib

SERVICE = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
PORTAL = "org.freedesktop.portal.Notification"
XML = """
  <interface name="org.freedesktop.Notifications">
    <method name="GetCapabilities"><arg type="as" direction="out"/></method>
    <method name="GetServerInformation">
      <arg type="s" direction="out"/><arg type="s" direction="out"/>
      <arg type="s" direction="out"/><arg type="s" direction="out"/>
    </method>
    <method name="Notify">
      <arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
      <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
      <arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/>
    </method>
    <method name="CloseNotification"><arg type="u" direction="in"/></method>
    <signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
    <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
  </interface>
  <interface name="org.freedesktop.portal.Notification">
    <property name="version" type="u" access="read"/>
    <method name="AddNotification"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/></method>
    <method name="RemoveNotification"><arg type="s" direction="in"/></method>
    <signal name="ActionInvoked"><arg type="s"/><arg type="s"/><arg type="av"/></signal>
  </interface>
"""


def option(options, key, signature, default=None):
    value = options.lookup_value(key, None)
    if value is None:
        return default
    if value.get_type_string() != signature:
        raise ValueError
    return value.unpack()


@dataclass
class Notice:
    sender: str
    number: int
    revision: int
    portal_id: str | None
    actions: dict
    timeout: int
    timer: int = 0

    def stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0


class Notifications:
    def __init__(self, bus, channel, desktop_path):
        self.bus = bus
        self.channel = channel
        self.desktop_path = desktop_path
        self.active = {}
        self.sequence = 0
        self.names = {}

    def owner_changed(self, name, old, new):
        # GApplication exports app.* actions at its well-known name's object
        # path. Always send to the original unique peer, even after a restart.
        if name.startswith(":"):
            return
        if old:
            self.names.pop(name, None)
        if new:
            self.names[name] = new

    def handle(self, sender, method, params):
        if method == "GetServerInformation":
            return GLib.Variant("(ssss)", ("Linux App on HL", "hanger-source", "1.0", "1.2"))
        if method == "GetCapabilities":
            return GLib.Variant("(as)", (["body", "actions", "sound"],))
        if method in ("RemoveNotification", "AddNotification"):
            key = params.get_child_value(0).get_string()
            old = next((n for n in self.active.values() if n.sender == sender and n.portal_id == key), None)
            if method == "RemoveNotification":
                if old:
                    self._close(old, 3)
                return
            self._portal(sender, key, old, params.get_child_value(1))
            return

        if method == "CloseNotification":
            old = self.active.get(params.unpack()[0])
            if old is None or old.sender != sender or old.portal_id is not None:
                raise ValueError
            self._close(old, 3)
            return

        app, replace, _, title, body, pairs, hints, timeout = map(params.get_child_value, range(8))
        old = self.active.get(replace.get_uint32())
        if old and (old.sender != sender or old.portal_id is not None):
            raise PermissionError
        pairs = pairs.unpack()
        if len(pairs) % 2:
            raise ValueError
        actions, labels = {}, []
        for name, label in zip(pairs[::2], pairs[1::2]):
            if name == "default":
                actions[-1] = (name, None)
            elif name and label and len(labels) < 4:
                actions[len(labels)] = (name, None)
                labels.append(label[:128])
        quiet = option(hints, "urgency", "y", 1) == 0
        mute = option(hints, "suppress-sound", "b", False)
        number = self._post(sender, old, None, title.get_string() or app.get_string(),
                            body.get_string(), labels, actions, quiet, mute, timeout.get_int32())
        return GLib.Variant("(u)", (number,))

    def _portal(self, sender, key, old, options):
        title = option(options, "title", "s", "")
        body = option(options, "body", "s", "")
        priority = option(options, "priority", "s", "normal")
        actions, labels = {}, []
        default = option(options, "default-action", "s")
        if default:
            actions[-1] = (default, options.lookup_value("default-action-target", None))
        buttons = options.lookup_value("buttons", GLib.VariantType.new("aa{sv}"))
        if buttons:
            for index in range(min(4, buttons.n_children())):
                button = buttons.get_child_value(index)
                action = option(button, "action", "s")
                label = option(button, "label", "s")
                if action and label:
                    actions[len(labels)] = (action, button.lookup_value("target", None))
                    labels.append(label[:128])
        self._post(sender, old, key, title, body, labels, actions, priority == "low", False, 0)

    def _post(self, sender, old, key, title, body, labels, actions, quiet, mute, timeout):
        if not title and not body:
            raise ValueError
        self.sequence += 1
        number = old.number if old else (self.sequence - 1) % 0xffffffff + 1
        if not old:
            while number in self.active:
                number = number % 0xffffffff + 1
            if len(self.active) >= 128:
                self._close(next(iter(self.active.values())), 1)
        # A fresh revision invalidates delayed authorizations, clicks and
        # expiration of the previous contents without changing the native ID.
        notice = Notice(sender, number, self.sequence, key, actions, timeout)
        self.channel.send({"op": "notify", "id": number, "revision": notice.revision,
                           "title": title[:256], "body": body[:4096], "labels": labels,
                           "quiet": quiet, "sound": not (quiet or mute)})
        if old:
            old.stop()
            self.active.pop(number)
        self.active[number] = notice
        return number

    def response(self, message):
        notice = self.active.get(message["id"])
        if not notice or notice.revision != message["revision"]:
            return
        event = message["event"]
        if event == "accepted":
            if notice.timeout > 0 and not notice.timer:
                notice.timer = GLib.timeout_add(notice.timeout, self._expire, notice)
            return
        if event == "action":
            action = notice.actions.get(message["index"])
            if action:
                self._invoke(notice, *action)
        self._close(notice, 4 if event == "failed" else 2, withdraw=False)

    def _invoke(self, notice, action, target):
        if notice.portal_id is None:
            self.bus.emit_signal(notice.sender, PATH, SERVICE, "ActionInvoked",
                                 GLib.Variant("(us)", (notice.number, action)))
            return
        args = [] if target is None else [target]
        if action.startswith("app."):
            for name, owner in self.names.items():
                if owner == notice.sender and Gio.Application.id_is_valid(name):
                    path = "/" + name.replace(".", "/").replace("-", "_")
                    self.bus.call(owner, path, "org.freedesktop.Application", "ActivateAction",
                                  GLib.Variant("(sava{sv})", (action[4:], args, {})), None,
                                  Gio.DBusCallFlags.NO_AUTO_START, 3000, None, None)
                    return
        self.bus.emit_signal(notice.sender, self.desktop_path, PORTAL, "ActionInvoked",
                             GLib.Variant("(ssav)", (notice.portal_id, action, args)))

    def _expire(self, notice):
        notice.timer = 0
        self._close(notice, 1)
        return False

    def _close(self, notice, reason, withdraw=True):
        if withdraw:
            self.channel.send({"op": "withdraw", "id": notice.number})
        self.active.pop(notice.number)
        notice.stop()
        if notice.portal_id is None:
            self.bus.emit_signal(notice.sender, PATH, SERVICE, "NotificationClosed",
                                 GLib.Variant("(uu)", (notice.number, reason)))

    def close(self):
        for notice in self.active.values():
            notice.stop()
        self.active.clear()
