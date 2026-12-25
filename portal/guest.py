# SPDX-License-Identifier: Apache-2.0
"""Export desktop interfaces on one Linux session bus, in the existing GLib loop."""
import os
import re
import runpy
import socket
import sys

from gi.repository import Gio, GLib

from .channel import Channel
from . import notifications

DESKTOP = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
MANAGER = "org.freedesktop.FileManager1"
MANAGER_PATH = "/org/freedesktop/FileManager1"
REQUEST = "org.freedesktop.portal.Request"
CHOOSER = "org.freedesktop.portal.FileChooser"
OPEN_URI = "org.freedesktop.portal.OpenURI"
APPLICATION = "org.freedesktop.Application"
BROWSER = "io.github.laoh.Browser"
DBUS = "org.freedesktop.DBus"

INTERFACES = Gio.DBusNodeInfo.new_for_xml("""
<node>
  <interface name="org.freedesktop.Application">
    <method name="Open">
      <arg type="as" direction="in"/><arg type="a{sv}" direction="in"/>
    </method>
  </interface>
  <interface name="org.freedesktop.portal.OpenURI">
    <property name="version" type="u" access="read"/>
    <method name="OpenURI">
      <arg type="s" direction="in"/><arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/><arg type="o" direction="out"/>
    </method>
  </interface>
  <interface name="org.freedesktop.portal.FileChooser">
    <property name="version" type="u" access="read"/>
    <method name="OpenFile">
      <arg type="s" direction="in"/><arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/><arg type="o" direction="out"/>
    </method>
    <method name="SaveFile">
      <arg type="s" direction="in"/><arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/><arg type="o" direction="out"/>
    </method>
  </interface>
  <interface name="org.freedesktop.portal.Request">
    <method name="Close"/>
    <signal name="Response"><arg type="u"/><arg type="a{sv}"/></signal>
  </interface>
  <interface name="org.freedesktop.FileManager1">
    <method name="ShowItems"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
    <method name="ShowFolders"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
  </interface>
""" + notifications.XML + """
</node>
""")


def error(invocation, kind):
    invocation.return_dbus_error("org.freedesktop.DBus.Error." + kind, "Desktop request " + kind)


class Desktop:
    def __init__(self, address, endpoint, features):
        self.features = frozenset(features)
        self.bus = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
            Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        self.bus.set_exit_on_close(False)
        self.registrations = []
        self.requests = {}
        self.calls = {}
        self.channel = None
        self.notifications = None
        self.ready = False
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(endpoint)
        self.listener.listen(1)
        self.source = GLib.io_add_watch(self.listener.fileno(), GLib.PRIORITY_DEFAULT,
                                        GLib.IO_IN, self._connect)
        self.owners = self.bus.signal_subscribe(DBUS, DBUS, "NameOwnerChanged",
                                                "/org/freedesktop/DBus", None,
                                                Gio.DBusSignalFlags.NONE, self._owner_changed)
        self.bus.connect("closed", lambda *_: self.close())

    def _connect(self, source, condition):
        sock, _ = self.listener.accept()
        self.source = 0
        self.listener.close()
        self.channel = Channel(sock, self._response, self._lost)
        self.channel.send({"op": "hello", "features": sorted(self.features)})
        return False

    def _export(self, name, path, *interfaces):
        # FileChooser and OpenURI share one well-known name and object path.
        for interface in interfaces:
            version = 3 if interface == CHOOSER else 1
            self.registrations.append(self.bus.register_object(
                path, INTERFACES.lookup_interface(interface), self._method,
                lambda *_, v=version: GLib.Variant("u", v), None))
        result = self.bus.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "RequestName",
                                    GLib.Variant("(su)", (name, 4)), None,
                                    Gio.DBusCallFlags.NONE, 3000, None)
        if result.unpack() != (1,):
            raise RuntimeError("Desktop name already owned")

    def _response(self, message):
        if not self.ready:
            if message.get("op") != "ready":
                raise ValueError("Desktop handshake failed")
            interfaces = []
            if self.features.intersection(("open", "save", "directory")):
                interfaces.append(CHOOSER)
            if "browser" in self.features:
                interfaces.append(OPEN_URI)
                self._export(BROWSER, "/" + BROWSER.replace(".", "/"), APPLICATION)
            if "notifications" in self.features:
                self.notifications = notifications.Notifications(self.bus, self.channel, PATH)
                interfaces.append(notifications.PORTAL)
                self._export(notifications.SERVICE, notifications.PATH, notifications.SERVICE)
            if interfaces:
                self._export(DESKTOP, PATH, *interfaces)
            if "reveal" in self.features:
                self._export(MANAGER, MANAGER_PATH, MANAGER)
            self.ready = True
            print("LAOH file portal ready", flush=True)
            return

        if message.get("op") == "notification" and self.notifications:
            self.notifications.response(message)
            return
        request_id = message["id"]
        status = message["status"]
        if request_id in self.calls:
            invocation = self.calls.pop(request_id)
            if status:
                error(invocation, "AccessDenied")
            else:
                invocation.return_value(None)
        elif request_id in self.requests:
            self._finish(request_id, status, message.get("uris"))

    def _method(self, connection, sender, path, interface, method, parameters, invocation):
        if not self.ready:
            return error(invocation, "Disconnected")
        if interface == REQUEST:
            key = next((key for key, peer in self.requests.items() if peer[:2] == (sender, path)), None)
            if not key:
                return error(invocation, "AccessDenied")
            self._finish(key, None)
            invocation.return_value(None)
            return

        if interface in (notifications.SERVICE, notifications.PORTAL):
            # Raw image hints can be large. Never unpack or forward them.
            if parameters.get_size() > 4 * 1024 * 1024:
                return error(invocation, "LimitsExceeded")
            try:
                result = self.notifications.handle(sender, method, parameters)
            except PermissionError:
                return error(invocation, "AccessDenied")
            except (ValueError, TypeError, GLib.Error):
                return error(invocation, "InvalidArgs")
            invocation.return_value(result)
            return
        if parameters.get_size() > 65536:
            return error(invocation, "LimitsExceeded")
        request_id = os.urandom(12).hex()
        if interface in (MANAGER, APPLICATION):
            uris, _ = parameters.unpack()
            if not 1 <= len(uris) <= 128 or len(self.calls) >= 8:
                return error(invocation, "LimitsExceeded")
            if interface == APPLICATION:
                # One URL per activation, just like the desktop entry's %u.
                if len(uris) != 1:
                    return error(invocation, "InvalidArgs")
                message = {"op": "browser", "uri": uris[0]}
            else:
                message = {"op": method, "uris": uris}
            try:
                self.channel.send({"id": request_id, **message})
            except ValueError:
                return error(invocation, "LimitsExceeded")
            self.calls[request_id] = invocation
            return

        if len(self.requests) >= 8:
            return error(invocation, "LimitsExceeded")
        parent, value, options = parameters.unpack()
        token = options.get("handle_token", request_id)
        if not isinstance(token, str) or not re.fullmatch("[A-Za-z0-9_]{1,255}", token):
            return error(invocation, "InvalidArgs")
        if interface == OPEN_URI:
            if options.get("ask") or options.get("writable"):
                return error(invocation, "NotSupported")
            message = {"op": "browser", "uri": value}
        else:
            operation = ("save" if method == "SaveFile" else
                         "directory" if options.get("directory") else "open")
            if operation not in self.features or options.get("choices"):
                return error(invocation, "NotSupported")
            message = {
                "op": operation, "parent": parent, "title": value,
                "multiple": bool(options.get("multiple")) and operation != "save",
                "name": options.get("current_name", ""),
                "filters": options.get("filters", []),
                "current": options.get("current_filter"),
            }
        handle = PATH + "/request/" + sender[1:].replace(".", "_") + "/" + token
        if any(peer[1] == handle for peer in self.requests.values()):
            return error(invocation, "InvalidArgs")
        rid = self.bus.register_object(handle, INTERFACES.lookup_interface(REQUEST),
                                       self._method, None, None)
        try:
            self.channel.send({"id": request_id, **message})
        except (TypeError, ValueError):
            self.bus.unregister_object(rid)
            return error(invocation, "InvalidArgs")
        self.requests[request_id] = (sender, handle, rid)
        invocation.return_value(GLib.Variant("(o)", (handle,)))

    def _finish(self, request_id, status, uris=None):
        sender, handle, rid = self.requests.pop(request_id)
        self.bus.unregister_object(rid)
        # Request.Close has no Response. Only the requesting peer receives
        # a normal completion, and a late native callback cannot finish a new request.
        if status is None:
            self.channel.send({"op": "close", "id": request_id})
            return
        results = {"uris": GLib.Variant("as", uris)} if status == 0 and uris is not None else {}
        self.bus.emit_signal(sender, handle, REQUEST, "Response",
                             GLib.Variant("(ua{sv})", (status, results)))

    def _owner_changed(self, bus, name, path, interface, signal, parameters):
        peer, old, new = parameters.unpack()
        if self.notifications:
            self.notifications.owner_changed(peer, old, new)
        if not new:
            for key, request in list(self.requests.items()):
                if peer == request[0]:
                    self._finish(key, None)

    def _lost(self):
        self.ready = False
        if self.notifications:
            self.notifications.close()
            self.notifications = None
        if not self.bus.is_closed():
            for key in list(self.requests):
                self._finish(key, 2)
        self.requests.clear()
        for invocation in self.calls.values():
            error(invocation, "Disconnected")
        self.calls.clear()
        for registration in self.registrations:
            self.bus.unregister_object(registration)
        self.registrations.clear()
        if not self.bus.is_closed():
            self.bus.signal_unsubscribe(self.owners)
            self.bus.close_sync(None)
        print("LAOH file portal closed", flush=True)

    def close(self):
        if self.source:
            GLib.source_remove(self.source)
            self.source = 0
            self.listener.close()
            self._lost()
        elif self.channel:
            self.channel.close()


if __name__ == "__main__":
    # Start before the display server. Its GLib main loop dispatches all
    # desktop calls, without a second Python interpreter or a desktop shell.
    service = Desktop(os.environ.pop("LAOH_PORTAL_BUS"), os.environ.pop("LAOH_PORTAL_SOCKET"),
                      os.environ.pop("LAOH_PORTAL_FEATURES").split(","))
    sys.argv.pop(0)
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    finally:
        service.close()
