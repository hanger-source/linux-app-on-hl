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

export async function download(artifacts, work, local, group) {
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
    console.log('正在下载 %s，共约 %s', group || artifacts.map(p => path.basename(p.file)).join('、'), amount);
    const result = spawnSync('/usr/bin/curl', args, { stdio: 'inherit' });
    if (result.error) throw result.error;
    if (result.status !== 0) {
      const missing = artifacts.find(p => !exists(p.file) || fs.statSync(p.file).size !== p.size);
      const name = missing ? path.basename(missing.file) : '组件';
      throw new Error(name + ' 下载未完成，curl 返回 ' + (result.status ?? result.signal) + '。');
    }
    for (const { file, target, size } of parts) {
      if (fs.statSync(file).size !== size) throw new Error('Xpra 下载分段长度不符');
      fs.appendFileSync(target, fs.readFileSync(file));
    }
  }
  for (const item of artifacts) {
    await verify(item.file, item.sha256);
    if (!group) console.log('已校验', path.basename(item.file));
  }
  if (group) console.log('已校验', group);
}

// Keep the runpath inside the bundle. Hard links share the runtime's
// actual library files and stay valid when Finder moves the application.
export function linkFrameworks(runtime, contents) {
  const source = path.join(runtime, 'mac/Contents/Frameworks');
  const target = path.join(contents, 'Frameworks');
  fs.mkdirSync(target);
  for (const item of fs.readdirSync(source, { withFileTypes: true })) {
    if (!item.name.endsWith('.dylib')) continue;
    const file = path.join(source, item.name);
    const dest = path.join(target, item.name);
    if (item.isFile()) {
      fs.linkSync(file, dest);
    } else if (item.isSymbolicLink()) {
      const link = fs.readlinkSync(file);
      if (link !== path.basename(link) || !link.endsWith('.dylib'))
        throw new Error('框架链接指向包外 ' + item.name);
      fs.symlinkSync(link, dest);
    }
  }
}

// Extract only the pinned dylib and its notice, without running a package
// manager or modifying the install name of any vendor binary.
function installGraphics(stage, moltenVK, work) {
  const root = path.join(work, 'graphics');
  fs.mkdirSync(root);
  const dir = 'molten-vk/' + moltenVK.version;
  run('/usr/bin/tar', ['-xf', moltenVK.file, '--no-same-owner', '-C', root,
    dir + '/lib/libMoltenVK.dylib', dir + '/LICENSE']);
  const file = path.join(root, dir, 'lib/libMoltenVK.dylib');
  if (!fs.lstatSync(file).isFile()) throw new Error('无效的 MoltenVK 动态库。');
  run('/usr/bin/codesign', ['--verify', '--strict', file]);
  fs.renameSync(file, path.join(stage, 'Frameworks/libMoltenVK.dylib'));
  fs.renameSync(path.join(root, dir, 'LICENSE'), path.join(stage, 'licenses/molten-vk.txt'));
  // libepoxy is already supplied by the pinned Xpra distribution.
  run('/usr/bin/codesign', ['--verify', '--strict', path.join(stage, 'mac/Contents/Frameworks/libepoxy.0.dylib')]);
}

// Interpret absolute Linux symlinks within the guest, including when a
// host tool reads the unpacked tree. Never traverse symlinked directories.
function localizeLinks(root) {
  for (const item of fs.readdirSync(root, { recursive: true, withFileTypes: true })) {
    if (!item.isSymbolicLink()) continue;
    const file = path.join(item.parentPath, item.name);
    const link = fs.readlinkSync(file);
    const absolute = path.isAbsolute(link);
    const target = absolute ? path.join(root, path.normalize(link)) : path.resolve(item.parentPath, link);
    if (target !== root && !target.startsWith(root + path.sep))
      throw new Error('链接超出 Linux 根目录 ' + path.relative(root, file));
    if (absolute) {
      fs.symlinkSync(path.relative(item.parentPath, target) || '.', file + '.laoh');
      fs.renameSync(file + '.laoh', file);
    }
  }
}

function extractLinux(packages, root, work) {
  fs.mkdirSync(root);
  for (const item of packages) {
    const name = path.basename(item.file).split('_')[0];
    if (name === 'base-files') {
      extractDeb(item.file, root, work, ['./usr/share/common-licenses']);
    } else if (name === 'pulseaudio') {
      // Start only the private audio server. No desktop autostart, system
      // service, network protocol or unrelated device discovery modules.
      const modules = './usr/lib/pulse-16.1+dfsg1/modules/';
      extractDeb(item.file, root, work, [
        './usr/bin/pulseaudio', './usr/share/alsa/pulse-alsa.conf',
        './usr/lib/aarch64-linux-gnu/pulseaudio/libpulsecore-16.1.so',
        ...['module-pipe-sink', 'module-pipe-source', 'module-native-protocol-unix',
          'libprotocol-native'].map(file => modules + file + '.so'), './usr/share/doc/pulseaudio/',
      ]);
    } else if (name === 'libasound2-plugins') {
      extractDeb(item.file, root, work, [
        './usr/lib/aarch64-linux-gnu/alsa-lib/libasound_module_pcm_pulse.so',
        './usr/lib/aarch64-linux-gnu/alsa-lib/libasound_module_ctl_pulse.so',
        './usr/share/doc/libasound2-plugins/',
      ]);
    } else if (name === 'locales-all') {
      const locales = path.join(work, 'locales');
      fs.mkdirSync(locales);
      extractDeb(item.file, locales, work);
      localizeLinks(locales);
      // LC_* files can link into locales we don't install.
      for (const name of ['usr/lib/locale/zh_CN.utf8', 'usr/lib/locale/en_US.utf8', 'usr/share/doc/locales-all'])
        fs.cpSync(path.join(locales, name), path.join(root, name), { recursive: true, dereference: true });
    } else {
      extractDeb(item.file, root, work);
    }
  }
  localizeLinks(root);
  if (fs.readlinkSync(path.join(root, 'bin/sh')) !== 'dash') throw new Error('Debian /bin/sh 不匹配。');
}

function buildDesktopCaches(stage, work) {
  const root = path.join(stage, 'root');
  const arch = 'aarch64-linux-gnu';
  // Extracting debs skips maintainer triggers. GTK constructs its icon
  // widgets even when FileChooserNative delegates the dialog to a portal.
  for (const [tool, directory, output, argument = directory] of [
    ['/usr/lib/' + arch + '/glib-2.0/glib-compile-schemas', '/usr/share/glib-2.0/schemas', 'gschemas.compiled'],
    ['/usr/bin/update-mime-database', '/usr/share/mime', 'mime.cache'],
    ['/usr/lib/' + arch + '/libgtk-3-0/gtk-query-immodules-3.0',
      '/usr/lib/' + arch + '/gtk-3.0/3.0.0', 'immodules.cache', '--update-cache'],
  ]) {
    execFileSync(path.join(stage, 'bin/hl'), ['--sysroot', root, '--isolated', '--bind', root + ':/:ro',
      '--bind', root + directory + ':' + directory, '--guest-cwd', '/', path.join(root, tool), argument], {
      env: { PATH: '/usr/bin:/bin', HL_SKIP_TRAP_MEMORY: '1', HL_GUEST_LANG: 'C.UTF-8',
        LD_LIBRARY_PATH: '/lib/' + arch + ':/usr/lib/' + arch },
      cwd: work, stdio: 'inherit', timeout: 30000,
    });
    const result = fs.lstatSync(path.join(root, directory, output));
    if (!result.isFile() || !result.size) throw new Error(output + ' 未生成。');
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
    for (const program of ['hl', 'windows.dylib', 'notifications.dylib', 'media.dylib'])
      run('/usr/bin/codesign', ['--verify', '--strict', path.join(dest, 'bin', program)]);
    return dest;
  }
  const { archive, xpra, debian } = manifest;
  await download([archive], work, process.env.LAOH_RELEASE_DIR);
  await download(xpra.packages, work, process.env.LAOH_VENDOR_DIR);
  await download([manifest.moltenVK], work, process.env.LAOH_VENDOR_DIR, 'MoltenVK');
  // Bound curl's argument list and keep progress readable for large sets.
  for (let offset = 0; offset < debian.length; offset += 40) {
    const batch = debian.slice(offset, offset + 40);
    const group = 'Debian ' + (offset + 1) + '–' + (offset + batch.length) + '/' + debian.length;
    await download(batch, work, process.env.LAOH_VENDOR_DIR, group);
  }
  const stage = path.join(work, 'runtime');
  fs.mkdirSync(stage);
  console.log('正在组装共享运行环境', manifest.id);
  // The workspace is private. Preserve guest read and execute permissions.
  const previous = process.umask(0o022);
  try {
    extractLinux(debian, path.join(stage, 'root'), work);
    run('/usr/bin/tar', ['-xf', archive.file, '--no-same-owner', '-C', stage]);
  } finally {
    process.umask(previous);
  }
  fs.copyFileSync(process.execPath, path.join(stage, 'bin/node'));
  fs.copyFileSync(path.resolve(process.execPath, '../../LICENSE'), path.join(stage, 'licenses/node.txt'));
  installXpra(stage, xpra.packages, work);
  installGraphics(stage, manifest.moltenVK, work);
  for (const program of ['node', 'hl', 'hl-gpu', 'windows.dylib', 'notifications.dylib', 'media.dylib'])
    run('/usr/bin/codesign', ['--verify', '--strict', path.join(stage, 'bin', program)]);
  buildDesktopCaches(stage, work);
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
