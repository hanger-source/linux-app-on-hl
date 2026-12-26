// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

// The last installer without per-package receipts. Only its exact published
// runtime and archive pair qualify. Local development copies have distinct IDs.
const json = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const initial = json(path.join(import.meta.dirname, '0.2.10.json'));
const stat = file => fs.lstatSync(file, { throwIfNoEntry: false });
export const clone = (src, dest) => execFileSync('/bin/cp', ['-cRpP', src, dest]);

export function installedRuntime(runtimes, id) {
  if (!/^\d+\.\d+\.\d+-[0-9a-f]{16}$/.test(id)) return;
  const dir = path.join(runtimes, id);
  const info = stat(dir);
  if (!info?.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o022)) return;
  const marker = path.join(dir, 'runtime.json');
  if (!stat(marker)?.isFile()) return;
  let receipt = json(marker);
  if (receipt.id !== id || !/^[0-9a-f]{64}$/.test(receipt.archive)) return;
  if (!receipt.debian && id === initial.id && receipt.archive === initial.archive) receipt = initial;
  if (!Array.isArray(receipt.debian) || !Array.isArray(receipt.files)) return;
  const versions = json(path.join(dir, 'versions.json'));
  const patched = new Set(receipt.files.filter(f => f.startsWith('overlay/')).map(installedPath));
  return { dir, receipt, versions, patched };
}

export function runtimeSources(runtimes, preferred) {
  const ids = new Set([preferred, ...fs.readdirSync(runtimes)]);
  return [...ids].map(id => installedRuntime(runtimes, id)).filter(Boolean);
}

const python = {
  mac: 'mac/Contents/Resources/lib/python3.14',
  linux: 'linux/usr/lib/python3/dist-packages',
};
const linuxModule = file => installedPath(file).slice('linux/'.length);

export function installedPath(relative) {
  if (relative.split('/').some(part => !part || part === '.' || part === '..'))
    throw new Error('运行组件路径无效');
  return relative.replace(/^overlay\/(mac|linux)\//, (_, side) => python[side] + '/');
}

// The original vendor file is kept only when the project replaces it.
// A later release can remove an overlay without retaining a stale patch.
function original(source, file) {
  return path.join(source.dir, 'originals', installedPath(file));
}

export function restore(source, stage, prefix, patched) {
  for (const file of source.receipt.files) {
    if (!file.startsWith(prefix)) continue;
    const target = path.join(stage, installedPath(file));
    const upstream = original(source, file);
    const info = stat(upstream);
    if (!info && prefix !== 'root/') {
      patched.add(installedPath(file));
      continue;
    }
    // Move the staged copy only. A vendor link must remain a link.
    const retired = path.join(stage, '../retired', file);
    fs.mkdirSync(path.dirname(retired), { recursive: true });
    fs.renameSync(target, retired);
    if (info?.isSymbolicLink()) fs.symlinkSync(fs.readlinkSync(upstream), target);
    else if (info) fs.copyFileSync(upstream, target, fs.constants.COPYFILE_FICLONE);
  }
}

export function saveOriginal(stage, file) {
  const src = path.join(stage, installedPath(file));
  if (!stat(src)) return;
  const saved = path.join(stage, 'originals', installedPath(file));
  fs.mkdirSync(path.dirname(saved), { recursive: true });
  fs.renameSync(src, saved);
}

export function copyRuntime(source, stage) {
  for (const file of source.receipt.files) {
    const src = path.join(source.dir, installedPath(file));
    const dst = path.join(stage, file);
    fs.mkdirSync(path.dirname(dst), { recursive: true });
    fs.copyFileSync(src, dst, fs.constants.COPYFILE_FICLONE);
  }
}

export function xpraPackages(source, side, files, target) {
  const packages = source.versions.xpra.packages;
  // A pre-receipt installation lacks the original of a retired overlay.
  // Refresh only the package containing that module.
  const retired = source.receipt.files.filter(file => file.startsWith('overlay/' + side + '/') &&
    !files.includes(file) && !stat(original(source, file)));
  if (side === 'mac') return retired.length ? [] : packages.slice(0, 1);
  if (!retired.length) return packages.slice(1);
  return packages.slice(1).filter(item => target.some(p => p.sha256 === item.sha256) &&
    !retired.some(file => members(item).includes(linuxModule(file))));
}

let index;
export function members(item) {
  index ??= json(path.join(import.meta.dirname, 'package-files.json'));
  const files = index[item.sha256];
  if (!files?.length) throw new Error('缺少依赖文件目录 ' + path.basename(item.url));
  return files;
}

// Construct the target set, never merge a changed package over its old
// version. In particular a removed .so or symlink must not survive an update.
export function copyMembers(source, side, dest, names, patched) {
  const src = path.join(source.dir, side);
  for (let name of names) {
    name = name.replace(/^\.\//, '');
    const dir = name.endsWith('/');
    if (dir) name = name.slice(0, -1);
    if (name.split('/').some(s => !s || s === '.' || s === '..')) throw new Error('依赖文件路径无效');
    const out = path.join(dest, name);
    if (dir) {
      fs.mkdirSync(out, { recursive: true });
      continue;
    }
    fs.mkdirSync(path.dirname(out), { recursive: true });
    const saved = path.join(source.dir, 'originals', side, name);
    const from = stat(saved) ? saved : path.join(src, name);
    if (from !== saved && source.patched.has(side + '/' + name)) patched.add(side + '/' + name);
    const info = fs.lstatSync(from);
    if (info.isSymbolicLink()) fs.symlinkSync(fs.readlinkSync(from), out);
    else if (info.isDirectory()) clone(from, out);
    else if (info.isFile()) fs.copyFileSync(from, out, fs.constants.COPYFILE_FICLONE);
    else throw new Error('无效的依赖文件 ' + name);
  }
}
