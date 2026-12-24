// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';

// hl resolves a nested bind on open/stat. readdir still needs a directory
// entry for each file so that Fontconfig can discover the mounted faces.
export function fontBindings(session) {
  const files = JSON.parse(process.env.LAOH_SYSTEM_FONTS);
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
    bindings.push(file + ':' + target + '/' + name + ':ro');
    modified = Math.max(modified, stat.ctimeMs, stat.mtimeMs);
  }
  // Fontconfig validates the per-app cache against the directory timestamp.
  fs.utimesSync(directory, modified / 1000, modified / 1000);
  return bindings;
}
