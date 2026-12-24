// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { execFileSync } from 'node:child_process';

// hl needs a same-inode, writable host descriptor to pin a shared mapping.
// System files cannot supply it. Publish a user-owned copy, still mounted
// read-only in Linux. Concurrent sessions must never see a partial font.
function cachedFont(cache, file, stat) {
  const target = path.join(cache, path.basename(file));
  const changed = Math.floor(Math.max(stat.ctimeMs, stat.mtimeMs));
  const copy = fs.lstatSync(target, { throwIfNoEntry: false });
  if (copy?.isFile() && copy.uid === process.getuid() && (copy.mode & 0o777) === 0o600 &&
      copy.size === stat.size && Math.round(copy.mtimeMs) === changed) return target;

  const pending = path.join(cache, '.' + randomUUID());
  fs.copyFileSync(file, pending, fs.constants.COPYFILE_EXCL);
  try {
    fs.chmodSync(pending, 0o600);
    fs.utimesSync(pending, changed / 1000, changed / 1000);
    fs.renameSync(pending, target);
  } catch (error) {
    execFileSync('/usr/bin/trash', [pending]);
    throw error;
  }
  return target;
}

// hl resolves a nested bind on open/stat. readdir still needs a directory
// entry for each file so that Fontconfig can discover the mounted faces.
export function fontBindings(session) {
  const files = JSON.parse(process.env.LAOH_SYSTEM_FONTS);
  const cache = path.join(os.homedir(), 'Library/Caches/Linux App on HL/system-fonts');
  fs.mkdirSync(cache, { recursive: true, mode: 0o700 });
  const info = fs.lstatSync(cache);
  if (!info.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o077))
    throw new Error('系统字体缓存目录或权限无效');
  const directory = path.join(session, 'fonts');
  const target = '/usr/local/share/fonts';
  fs.mkdirSync(directory, { mode: 0o700 });
  const bindings = [directory + ':' + target + ':ro'];
  let modified = 0;
  for (const file of files) {
    const name = path.basename(file);
    const stat = fs.lstatSync(file);
    if (!stat.isFile() || file.includes(':') || !/\.(?:ttf|ttc|otf)$/i.test(name))
      throw new Error('无效的系统字体文件 ' + name);
    fs.writeFileSync(path.join(directory, name), '', { flag: 'wx', mode: 0o600 });
    const cached = cachedFont(cache, file, stat);
    bindings.push(cached + ':' + target + '/' + name + ':ro');
    modified = Math.max(modified, fs.statSync(cached).ctimeMs);
  }
  // Fontconfig validates the per-app cache against the directory timestamp.
  fs.utimesSync(directory, modified / 1000, modified / 1000);
  return bindings;
}
