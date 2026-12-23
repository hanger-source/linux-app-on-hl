// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import { pipeline } from 'node:stream/promises';

export const run = (file, args) => execFileSync(file, args, { stdio: 'inherit' });
export const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
export const exists = file => Boolean(fs.lstatSync(file, { throwIfNoEntry: false }));
export const trash = file => run('/usr/bin/trash', [file]);

export async function verify(file, expected) {
  if (!fs.lstatSync(file).isFile()) throw new Error('需要普通文件 ' + path.basename(file));
  const hash = createHash('sha256');
  await pipeline(fs.createReadStream(file), hash);
  if (hash.digest('hex') !== expected) throw new Error('SHA-256 校验失败 ' + path.basename(file));
}

export function extractDeb(file, dest, work, members = []) {
  const payload = path.join(work, path.basename(file) + '-payload');
  fs.mkdirSync(payload);
  run('/usr/bin/tar', ['-xf', file, '-C', payload, 'data.tar.xz']);
  run('/usr/bin/tar', ['-xf', path.join(payload, 'data.tar.xz'), '--no-same-owner', '-C', dest, ...members]);
}

export async function download(artifacts, work, local) {
  const parts = [];
  const args = ['-q', '--parallel', '--parallel-max', '6', '--fail-early'];
  let first = true;
  for (const artifact of artifacts) {
    const url = new URL(artifact.url);
    if (url.protocol !== 'https:') throw new Error('安装包必须使用 HTTPS');
    artifact.file = path.resolve(local || work, path.basename(url.pathname));
    if (local) continue;
    // Both Xpra package endpoints serve byte ranges. Keep each request
    // short even on slow links. A closed connection can return curl 18,
    // which --retry alone does not retry. Each GET owns a regular file.
    const partSize = url.hostname === 'xpra.org' ? 1024 * 1024 : artifact.size;
    const split = artifact.size > partSize;
    for (let start = 0; start < artifact.size; start += partSize) {
      if (!first) args.push('--next');
      first = false;
      args.push('--fail', '--location', '--show-error', '--retry', '3', '--retry-all-errors', '--connect-timeout', '20',
        '--proto', '=https', '--proto-redir', '=https', '--speed-limit', '1024', '--speed-time', '60');
      const end = Math.min(start + partSize, artifact.size) - 1;
      let file = artifact.file;
      if (split) {
        file += '.' + start;
        args.push('--range', start + '-' + end);
        parts.push({ file, target: artifact.file, size: end - start + 1 });
      }
      args.push('--max-filesize', String(end - start + 1), '--output', file, url.href);
    }
  }
  if (!local) {
    const bytes = artifacts.reduce((n, p) => n + p.size, 0);
    const amount = bytes >= 2 ** 20 ? Math.ceil(bytes / 2 ** 20) + ' MiB' : Math.ceil(bytes / 1024) + ' KiB';
    console.log('正在下载 %s，共约 %s', artifacts.map(p => path.basename(p.file)).join('、'), amount);
    const result = spawnSync('/usr/bin/curl', args, { stdio: 'inherit' });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error('组件下载失败，curl 返回 ' + (result.status ?? result.signal) + '。');
    for (const { file, target, size } of parts) {
      if (fs.statSync(file).size !== size) throw new Error('Xpra 下载分段长度不符');
      fs.appendFileSync(target, fs.readFileSync(file));
    }
  }
  for (const item of artifacts) {
    await verify(item.file, item.sha256);
    console.log('已校验', path.basename(item.file));
  }
}

function installXpra(stage, packages, work) {
  const [mac, ...linux] = packages;
  execFileSync('/usr/sbin/pkgutil', ['--check-signature', mac.file]);
  const extracted = path.join(work, 'xpra-package');
  run('/usr/sbin/pkgutil', ['--expand-full', mac.file, extracted]);
  fs.mkdirSync(path.join(stage, 'mac'));
  fs.renameSync(path.join(extracted, 'base.pkg/Payload/Applications/Xpra.app/Contents'),
    path.join(stage, 'mac/Contents'));
  fs.mkdirSync(path.join(stage, 'linux'));
  for (const item of linux) extractDeb(item.file, path.join(stage, 'linux'), work);
  for (const [side, directory] of [
    ['mac', 'mac/Contents/Resources/lib/python3.14'], ['linux', 'linux/usr/lib/python3/dist-packages'],
  ]) {
    const overlay = path.join(stage, 'overlay', side);
    for (const name of fs.readdirSync(overlay, { recursive: true })) {
      const source = path.join(overlay, name);
      if (fs.lstatSync(source).isDirectory()) continue;
      const target = path.join(stage, directory, name);
      if (!name.endsWith('.py') || !fs.lstatSync(target).isFile())
        throw new Error('Xpra 包和适配文件不匹配 ' + name);
      fs.renameSync(source, target);
    }
  }
  fs.renameSync(path.join(stage, 'overlay'), path.join(work, 'overlay'));
}

export async function prepareRuntime(manifest, runtimes, work) {
  const dest = path.join(runtimes, manifest.id);
  const marker = 'runtime.json';
  fs.mkdirSync(runtimes, { recursive: true });
  if (exists(dest)) {
    const saved = read(path.join(dest, marker));
    if (fs.lstatSync(dest).isSymbolicLink() || saved.id !== manifest.id ||
        saved.archive !== manifest.archive.sha256)
      throw new Error('已有运行目录和此安装器版本冲突，已保留原目录。');
    console.log('复用共享运行环境', manifest.id);
    for (const program of ['hl', 'windows.dylib'])
      run('/usr/bin/codesign', ['--verify', '--strict', path.join(dest, 'bin', program)]);
    return dest;
  }
  const { archive, xpra } = manifest;
  await download([archive], work, process.env.LAOH_RELEASE_DIR);
  await download(xpra.packages, work, process.env.LAOH_VENDOR_DIR);
  const stage = path.join(work, 'runtime');
  fs.mkdirSync(stage);
  console.log('正在组装共享运行环境', manifest.id);
  run('/usr/bin/tar', ['-xf', archive.file, '--no-same-owner', '-C', stage]);
  fs.copyFileSync(process.execPath, path.join(stage, 'bin/node'));
  fs.copyFileSync(path.resolve(process.execPath, '../../LICENSE'), path.join(stage, 'licenses/node.txt'));
  installXpra(stage, xpra.packages, work);
  for (const program of ['node', 'hl', 'windows.dylib'])
    run('/usr/bin/codesign', ['--verify', '--strict', path.join(stage, 'bin', program)]);
  fs.writeFileSync(path.join(stage, marker), JSON.stringify({
    id: manifest.id, archive: archive.sha256,
  }) + '\n', { flag: 'wx' });
  fs.renameSync(stage, dest);
  return dest;
}

// Each installed .app links the version receipt into its signed resources.
// Even an older app left in the Trash retains a reference until it is gone.
export function prune(runtimes, pinned) {
  if (!exists(runtimes)) return;
  for (const item of fs.readdirSync(runtimes, { withFileTypes: true })) {
    if (!item.isDirectory() || !/^\d+\.\d+\.\d+-[a-f0-9]{16}$/.test(item.name)) continue;
    const runtime = path.join(runtimes, item.name);
    const marker = path.join(runtime, 'runtime.json');
    const receipt = fs.lstatSync(marker, { throwIfNoEntry: false });
    if (!receipt?.isFile() || read(marker).id !== item.name) continue;
    if (pinned.has(item.name) || receipt.nlink !== 1) {
      console.log('保留有引用的运行环境', item.name);
      continue;
    }
    const files = ['windows.dylib', 'hl', 'node'].map(f => path.join(runtime, 'bin', f));
    const open = spawnSync('/usr/sbin/lsof', ['-t', '--', ...files], { encoding: 'utf8' });
    if (open.status !== 1 || open.stdout || open.stderr) {
      console.log('无法确认运行环境空闲，已保留', item.name);
      continue;
    }
    trash(runtime);
    console.log('已移入废纸篓', item.name);
  }
}
