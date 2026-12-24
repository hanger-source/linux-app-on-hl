// The session owner supplies the private D-Bus, display and process lifecycle.
import path from 'node:path';
import fs from 'node:fs';

export const inputEnvironment = {
  QT_IM_MODULE: 'fcitx', GTK_IM_MODULE: 'fcitx', XMODIFIERS: '@im=fcitx',
};

export async function startInput({ root, session, bus, displayProcess, ready, env }) {
  const config = path.join(session, 'home/.config/fcitx5');
  fs.mkdirSync(config, { recursive: true, mode: 0o700 });
  fs.writeFileSync(path.join(config, 'profile'), `[Groups/0]
Name=Default
Default Layout=us
DefaultIM=keyboard-us

[Groups/0/Items/0]
Name=keyboard-us
Layout=

[GroupOrder]
0=Default
`, { flag: 'wx', mode: 0o600 });
  // /run/ime (bus) is visible to apps. Its sibling is private to the renderer
  // and the display services. No client app needs access to the edit channel.
  env.LAOH_INPUT_SOCKET = path.join(session, 'run/laoh-input');
  const child = displayProcess('Fcitx5', path.join(root, 'usr/bin/fcitx5'), [
    '--disable', 'all', '--enable', 'keyboard,dbus,dbusfrontend,xcb,xim,laoh',
  ], [], { DBUS_SESSION_BUS_ADDRESS: 'unix:path=' + bus, HL_GUEST_LANG: 'zh_CN.UTF-8' });
  await ready('Fcitx5 macOS', () =>
    fs.lstatSync(env.LAOH_INPUT_SOCKET, { throwIfNoEntry: false })?.isSocket(), 15000);
  return child;
}
