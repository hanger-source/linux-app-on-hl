# SPDX-License-Identifier: Apache-2.0
"""Export desktop interfaces on one Linux session bus, in the existing GLib loop."""
import os
import re
import runpy
import socket
import sys

from gi.repository import Gio, GLib

from .channel import Channel

DESKTOP = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
MANAGER = "org.freedesktop.FileManager1"
MANAGER_PATH = "/org/freedesktop/FileManager1"
REQUEST = "org.freedesktop.portal.Request"
CHOOSER = "org.freedesktop.portal.FileChooser"
DBUS = "org.freedesktop.DBus"

INTERFACES = Gio.DBusNodeInfo.new_for_xml("""
<node>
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
</node>
""")


def error(invocation, kind):
    invocation.return_dbus_error("org.freedesktop.DBus.Error." + kind, "File request " + kind)


class Desktop:
    def __init__(self, address, endpoint, features):
        self.features = frozenset(features)
        self.bus = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
            Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        self.bus.set_exit_on_close(False)
        self.registrations = []
        self.request = None
        self.manager = {}
        self.channel = None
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

    def _export(self, name, path, interface):
        self.registrations.append(self.bus.register_object(
            path, INTERFACES.lookup_interface(interface), self._method,
            lambda *_: GLib.Variant("u", 3), None))
        result = self.bus.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "RequestName",
                                    GLib.Variant("(su)", (name, 4)), None,
                                    Gio.DBusCallFlags.NONE, 3000, None)
        if result.unpack() != (1,):
            raise RuntimeError("Desktop name already owned")

    def _response(self, message):
        if not self.ready:
            if message.get("op") != "ready":
                raise ValueError("Desktop handshake failed")
            if self.features.intersection(("open", "save", "directory")):
                self._export(DESKTOP, PATH, CHOOSER)
            if "reveal" in self.features:
                self._export(MANAGER, MANAGER_PATH, MANAGER)
            self.ready = True
            print("LAOH file portal ready", flush=True)
            return

        request_id = message["id"]
        status = message["status"]
        if request_id in self.manager:
            invocation = self.manager.pop(request_id)
            if status:
                error(invocation, "AccessDenied")
            else:
                invocation.return_value(None)
        elif self.request and self.request[0] == request_id:
            self._finish(status, message.get("uris"))

    def _method(self, connection, sender, path, interface, method, parameters, invocation):
        if not self.ready:
            return error(invocation, "Disconnected")
        if interface == REQUEST:
            if not self.request or self.request[1:3] != (sender, path):
                return error(invocation, "AccessDenied")
            self._finish(None)
            invocation.return_value(None)
            return

        if parameters.get_size() > 65536:
            return error(invocation, "LimitsExceeded")
        request_id = os.urandom(12).hex()
        if interface == MANAGER:
            uris, _ = parameters.unpack()
            if not 1 <= len(uris) <= 128 or len(self.manager) >= 8:
                return error(invocation, "LimitsExceeded")
            try:
                self.channel.send({"op": method, "id": request_id, "uris": uris})
            except ValueError:
                return error(invocation, "LimitsExceeded")
            self.manager[request_id] = invocation
            return

        if self.request:
            return error(invocation, "LimitsExceeded")
        parent, title, options = parameters.unpack()
        token = options.get("handle_token", request_id)
        if not isinstance(token, str) or not re.fullmatch("[A-Za-z0-9_]{1,255}", token):
            return error(invocation, "InvalidArgs")
        operation = ("save" if method == "SaveFile" else
                     "directory" if options.get("directory") else "open")
        if operation not in self.features or options.get("choices"):
            return error(invocation, "NotSupported")
        handle = PATH + "/request/" + sender[1:].replace(".", "_") + "/" + token
        rid = self.bus.register_object(handle, INTERFACES.lookup_interface(REQUEST),
                                       self._method, None, None)
        try:
            self.channel.send({
                "op": operation, "id": request_id, "parent": parent, "title": title,
                "multiple": bool(options.get("multiple")) and operation != "save",
                "name": options.get("current_name", ""),
                "filters": options.get("filters", []),
                "current": options.get("current_filter"),
            })
        except (TypeError, ValueError):
            self.bus.unregister_object(rid)
            return error(invocation, "InvalidArgs")
        self.request = (request_id, sender, handle, rid)
        invocation.return_value(GLib.Variant("(o)", (handle,)))

    def _finish(self, status, uris=None):
        request_id, sender, handle, rid = self.request
        self.request = None
        self.bus.unregister_object(rid)
        # Request.Close has no Response. Only the requesting peer receives
        # a normal completion, and a late native callback cannot finish a new request.
        if status is None:
            self.channel.send({"op": "close", "id": request_id})
            return
        results = {"uris": GLib.Variant("as", uris)} if status == 0 else {}
        self.bus.emit_signal(sender, handle, REQUEST, "Response",
                             GLib.Variant("(ua{sv})", (status, results)))

    def _owner_changed(self, bus, name, path, interface, signal, parameters):
        if self.request:
            peer, old, new = parameters.unpack()
            if peer == self.request[1] and not new:
                self._finish(None)

    def _lost(self):
        self.ready = False
        if self.request and not self.bus.is_closed():
            self._finish(2)
        self.request = None
        for invocation in self.manager.values():
            error(invocation, "Disconnected")
        self.manager.clear()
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
