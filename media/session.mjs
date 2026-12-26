// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';
import { createInterface } from 'node:readline';

const arch = 'aarch64-linux-gnu';
const audioEnv = {
  PULSE_RUNTIME_PATH: '/run/av/pulse', PULSE_STATE_PATH: '/run/av/state',
  PULSE_COOKIE: '/run/av/pulse/cookie', PULSE_SERVER: 'unix:/run/av/pulse/native',
  LD_LIBRARY_PATH: ['/lib/' + arch, '/usr/lib/' + arch, '/usr/lib/' + arch + '/pulseaudio',
    '/usr/lib/pulse-16.1+dfsg1/modules'].join(':'),
};

// libudev resolves the class link to the device, reads its uevent, and
// matches major/minor to the initialized-device record in /run/udev.
function cameraClass(dir) {
  const dev = 'devices/virtual/video4linux/video0';
  for (const sub of ['sys/' + dev, 'sys/bus', 'sys/class/video4linux', 'sys/dev/char', 'udev/data'])
    fs.mkdirSync(path.join(dir, sub), { recursive: true, mode: 0o700 });
  const file = (name, data) => fs.writeFileSync(path.join(dir, name), data, { flag: 'wx', mode: 0o600 });
  const link = (name, to) => fs.symlinkSync(to, path.join(dir, name));
  link('sys/class/video4linux/video0', '../../' + dev);
  link('sys/dev/char/81:0', '../../' + dev);
  link('sys/' + dev + '/subsystem', '../../../../class/video4linux');
  file('sys/' + dev + '/uevent', 'MAJOR=81\nMINOR=0\nDEVNAME=video0\n');
  file('sys/' + dev + '/dev', '81:0\n');
  file('sys/' + dev + '/name', 'Mac Camera\n');
  file('sys/' + dev + '/index', '0\n');
  file('udev/data/c81:0', 'I:1\nE:ID_V4L_VERSION=2\nE:ID_V4L_CAPABILITIES=:capture:\nE:ID_V4L_PRODUCT=Mac Camera\n');
}

// The window process owns AVFoundation and both audio queues. Only the
// independent sound server and its source observer can see the raw FIFOs.
export async function startMedia({ root, session, displayProcess, ready, env }) {
  const dir = path.join(session, 'av');
  for (const sub of ['pulse', 'state'])
    fs.mkdirSync(path.join(dir, sub), { recursive: true, mode: 0o700 });
  cameraClass(dir);
  const bind = [[dir, '/run/av']];
  displayProcess('Audio', path.join(root, 'usr/bin/pulseaudio'), [
    '--daemonize=no', '--use-pid-file=no', '--exit-idle-time=-1', '--disable-shm=yes',
    '--disallow-module-loading=yes', '--disallow-exit=yes', '--high-priority=no', '--realtime=no',
    '--log-target=stderr', '--log-level=error', '-n', '-F', '/usr/share/laoh/audio.pa',
  ], bind, audioEnv);
  const stat = name => fs.lstatSync(path.join(dir, name), { throwIfNoEntry: false });
  await ready('音频服务', () => stat('pulse/native')?.isSocket() && stat('pulse/cookie')?.size === 256
    && stat('speaker')?.isFIFO() && stat('mic')?.isFIFO(), 12000);
  env.LAOH_MEDIA_DIR = dir;
  return async () => {
    await ready('Mac 音视频接口', () => stat('control')?.isSocket() && stat('camera')?.isSocket(), 12000);
    const io = displayProcess('AudioIO', path.join(root, 'usr/libexec/laoh-audio'), [], bind, audioEnv);
    let connected = false;
    createInterface({ input: io.stdout }).on('line', line => {
      if (line === 'Microphone observer ready') connected = true;
    });
    await ready('麦克风状态监听', () => connected, 12000);
  };
}

export function connectMedia({ root, session, args, env }) {
  const dir = path.join(session, 'av');
  args.push('--bind', path.join(dir, 'pulse') + ':/run/pulse:ro',
    // libpulse opens its private session cookie O_RDWR|O_CREAT for locking.
    // Keep the socket directory read-only and expose only this one file.
    '--bind', path.join(dir, 'pulse/cookie') + ':/run/pulse/cookie',
    '--bind', path.join(root, 'usr/share/alsa/pulse-alsa.conf') + ':/etc/asound.conf:ro',
    '--camera', path.join(dir, 'camera'),
    '--bind', path.join(dir, 'sys') + ':/sys:ro',
    '--bind', path.join(dir, 'udev') + ':/run/udev:ro');
  env.PULSE_SERVER = 'unix:/run/pulse/native';
  env.PULSE_COOKIE = '/run/pulse/cookie';
}
