// SPDX-License-Identifier: Apache-2.0
// Exercise the installed binder and hl together. A system font readable
// with open(2) can still fail a renderer's MAP_SHARED with EOPNOTSUPP.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const runtime = path.resolve(process.argv[2]);
const root = path.join(runtime, 'root');
const { fontBindings } = await import(pathToFileURL(path.join(runtime, 'share/fonts.mjs')));
const session = fs.mkdtempSync(path.join(os.tmpdir(), 'laoh-fonts-'));
try {
  process.env.HOME = session;
  process.env.LAOH_SYSTEM_FONTS = JSON.stringify(['/System/Library/Fonts/SFNS.ttf']);
  const mounts = fontBindings(session).flatMap(binding => ['--bind', binding]);
  execFileSync(path.join(runtime, 'bin/hl'), [
    '--sysroot', root, '--isolated', '--bind', root + ':/:ro', ...mounts,
    '--guest-home', '/home/user', '--guest-cwd', '/', path.join(root, 'usr/bin/python3.11'), '-B', '-',
  ], {
    env: { HOME: '/home/user', TMPDIR: session, PATH: '/usr/bin:/bin', HL_SKIP_TRAP_MEMORY: '1' },
    timeout: 10000,
    input: `
import errno, mmap, os
font = '/usr/local/share/fonts/SFNS.ttf'
with open(font, 'rb') as source:
    with mmap.mmap(source.fileno(), 0, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ) as view:
        assert len(view) > 4096 and view[:4096] == source.read(4096)
try:
    os.open(font, os.O_RDWR)
except OSError as exc:
    assert exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
else:
    raise AssertionError('writable system font mount')
`,
  });
} finally {
  execFileSync('/usr/bin/trash', [session]);
}
