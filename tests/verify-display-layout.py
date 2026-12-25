# SPDX-License-Identifier: Apache-2.0
"""Exercise the packaged Quartz client without moving windows or changing displays."""
from types import SimpleNamespace

from Foundation import NSMakeRect
import xpra.scripts.run
from xpra.client.gtk3.subsystem.display import Gtk3DisplayClient
from xpra.client.gtk3.window.base import GTKClientWindowBase, MoveResize
from xpra.gtk import info
from xpra.platform.darwin import gui


def screen(number, frame, work):
    return SimpleNamespace(frame=lambda: NSMakeRect(*frame), visibleFrame=lambda: NSMakeRect(*work),
                           deviceDescription=lambda: {"NSScreenNumber": number})


# A Retina laptop and a left-hand screen whose top is 781 points higher.
# Quartz can keep GTK's old origin even after unplugging the outer screen.
screens = [screen(1, (0, 0, 1512, 982), (0, 0, 1512, 949))]
gtk = {0: dict(primary=True, workarea=(5120, 1628, 3024, 1898))}
gui.NSScreen = SimpleNamespace(screens=lambda: screens)
gui.get_display_name = lambda number: str(number)
gui.add_monitor_colour_info = lambda *_: None
info.get_monitors_info = lambda *_: gtk
display = Gtk3DisplayClient()
# Legacy GTK queries still report the laptop alone throughout the change.
display.get_root_size = lambda: (1512, 982)
display.get_screen_sizes = lambda *_: []
display.xscale = display.yscale = 0.5
display.dpi = 48


def sync(size, origin):
    display._last_screen_settings = display.get_screen_settings()
    assert display._last_screen_settings[:2] == size
    assert display.get_server_position(display.cp(2684, 1155)) == origin
    assert display.get_client_position(*origin) == (2684, 1155)


sync((3024, 1964), (248, 748))
display.suspend_screen_size_change(None)
screens.append(screen(2, (-2560, 323, 2560, 1440), (-2560, 387, 2560, 1346)))
gtk[0]["primary"] = False
gtk[1] = dict(primary=False, workarea=(0, 60, 5120, 2692))
# No CoreGraphics callback arrived during sleep.
display.resume_screen_size_change(None)
assert display.screen_size_change_timer
display.cancel_screen_size_change_timer()
sync((8144, 3526), (5368, 2310))
assert display.get_client_position(520, 384) == (260, 192)
window = SimpleNamespace(wid=1, _fullscreen=False, _maximized=False, is_OR=lambda: False,
                         get_decorated=lambda: False, get_subsystem=lambda _: display)
window.reachable_position = lambda *args, **kw: GTKClientWindowBase.reachable_position(window, *args, **kw)
for position in ((260, 192), (2320, 1080), (2684, 1155)):
    assert window.reachable_position(*position, 830, 524) == position

# A screen change in the middle of a drag must not move the window to
# the centre of the laptop while its title bar is crossing the gap.
moves = []
window._iconified = False
window.get_mapped = lambda: True
window.get_drawing_area_geometry = lambda: (2920, 390, 830, 524)
window.get_window = lambda: SimpleNamespace(move=lambda x, y: moves.append((x, y)))
window.moveresize_event = (0, 0, MoveResize.MOVE, 1, [1], 2920, 390, 830, 524)
GTKClientWindowBase.ensure_visible(window, layout_changed=True)
assert not moves

screens.pop()
gtk.pop(1)
sync((3024, 1964), (248, 748))
window.get_drawing_area_geometry = lambda: (260, 192, 830, 524)
window.cancel_moveresize_timer = window.cancel_moveresize_polling = window.cancel_moveresize_cursor = lambda: None
window.ensure_visible = lambda **kw: GTKClientWindowBase.ensure_visible(window, **kw)
window.moveresize_data = ()
GTKClientWindowBase.end_moveresize(window)
assert len(moves) == 1 and moves[0][0] >= 2560 and moves[0][1] >= 814
print("跨屏拖动、主屏标记缺失和拔屏后坐标检查通过。")
