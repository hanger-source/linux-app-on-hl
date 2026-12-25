"""Install the native text client at the Xpra GTK/Quartz event boundary."""
import ctypes as c
import os
from pathlib import Path


def connect(scale):
    from xpra.client.gtk3.window.keyboard import KeyboardWindow

    runtime = Path(__file__).resolve().parents[2]
    frameworks = runtime / "mac/Contents/Frameworks"
    gdk = c.CDLL(str(frameworks / "libgdk-3.0.dylib"))
    gtk = c.CDLL(str(frameworks / "libgtk-3.0.dylib"))
    native = c.CDLL(str(runtime / "bin/ime.dylib"))
    native.laoh_input_open.argtypes = (c.c_char_p, c.c_double)
    native.laoh_input_open.restype = c.c_void_p
    native.laoh_input_close.argtypes = (c.c_void_p,)
    native.laoh_input_close.restype = None
    gdk.gdk_quartz_event_get_nsevent.argtypes = (c.c_void_p,)
    gdk.gdk_quartz_event_get_nsevent.restype = c.c_void_p
    gtk.gtk_get_current_event.argtypes = ()
    gtk.gtk_get_current_event.restype = c.c_void_p
    gdk.gdk_event_free.argtypes = (c.c_void_p,)
    gdk.gdk_event_free.restype = None
    native.laoh_input_key.argtypes = (c.c_void_p, c.c_void_p, c.c_int32, c.c_int32)
    native.laoh_input_key.restype = c.c_bool
    client = native.laoh_input_open(os.fsencode(os.environ["LAOH_INPUT_SOCKET"]), scale)
    if not client:
        raise ConnectionError("Cannot connect to session input service")

    # GDK_FILTER_REMOVE on Quartz sends the event on to NSApp, which would
    # interpret it a second time. Consume the translated key on the Xpra
    # window before it becomes an X11 packet. Native dialogs stay untouched.
    def intercept(original):
        def key(window, widget, event):
            current = gtk.gtk_get_current_event()
            if current:
                try:
                    ns_event = gdk.gdk_quartz_event_get_nsevent(current)
                    if ns_event:
                        # Match Xpra's map/configure packet, including a nonzero
                        # Quartz origin after a monitor has been removed.
                        display = window.get_subsystem("display")
                        origin = display.get_server_position(display.cp(*window._pos))
                        if native.laoh_input_key(client, ns_event, *origin):
                            return True
                finally:
                    gdk.gdk_event_free(current)
            return original(window, widget, event)
        return key

    press = KeyboardWindow.handle_key_press_event
    release = KeyboardWindow.handle_key_release_event
    KeyboardWindow.handle_key_press_event = intercept(press)
    KeyboardWindow.handle_key_release_event = intercept(release)

    def close():
        KeyboardWindow.handle_key_press_event = press
        KeyboardWindow.handle_key_release_event = release
        native.laoh_input_close(client)

    return close
