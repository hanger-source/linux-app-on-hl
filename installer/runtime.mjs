// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import { pipeline } from 'node:stream/promises';
import { clone, copyMembers, copyRuntime, installedPath, members, restore,
  runtimeSources, saveOriginal, xpraPackages } from './upgrade.mjs';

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

// Keep extraction and local selection in sync for partially installed packages.
const pulseModules = './usr/lib/pulse-16.1+dfsg1/modules/';
const selected = {
  'base-files': ['./usr/share/common-licenses'],
  pulseaudio: [
    './usr/bin/pulseaudio', './usr/share/alsa/pulse-alsa.conf',
    './usr/lib/aarch64-linux-gnu/pulseaudio/libpulsecore-16.1.so',
    ...['module-pipe-sink', 'module-pipe-source', 'module-native-protocol-unix',
      'libprotocol-native'].map(file => pulseModules + file + '.so'), './usr/share/doc/pulseaudio'],
  'libasound2-plugins': [
    './usr/lib/aarch64-linux-gnu/alsa-lib/libasound_module_pcm_pulse.so',
    './usr/lib/aarch64-linux-gnu/alsa-lib/libasound_module_ctl_pulse.so',
    './usr/share/doc/libasound2-plugins'],
  'locales-all': ['usr/lib/locale/zh_CN.utf8', 'usr/lib/locale/en_US.utf8', 'usr/share/doc/locales-all'],
};

function extractPackage(item, dest, work, linux) {
  const name = path.basename(item.url).split('_')[0];
  if (linux && name === 'locales-all') {
    const locales = path.join(work, 'locales');
    fs.mkdirSync(locales);
    extractDeb(item.file, locales, work);
    localizeLinks(locales);
    for (const entry of selected[name])
      fs.cpSync(path.join(locales, entry), path.join(dest, entry), { recursive: true, dereference: true });
  } else {
    extractDeb(item.file, dest, work, linux ? selected[name] : []);
  }
}

export async function installPackages({ stage, work, sources, files, patched }, side, packages) {
  const root = side === 'root';
  const dest = path.join(stage, side);
  const available = new Map();
  let complete;
  for (const source of sources) {
    const hashes = root ? source.receipt.debian :
      xpraPackages(source, 'linux', files, packages).map(item => item.sha256);
    const count = root ? source.receipt.debian.length : source.versions.xpra.packages.length - 1;
    if (count === packages.length && packages.every((p, i) => p.sha256 === hashes[i])) {
      complete = source;
      break;
    }
    for (const hash of hashes) if (!available.has(hash)) available.set(hash, source);
  }
  const group = root ? 'Debian' : 'Xpra Linux';
  if (complete) {
    console.log('复用', group, packages.length, '个包');
    clone(path.join(complete.dir, side), dest);
    restore(complete, stage, root ? 'root/' : 'overlay/linux/', patched);
    return true;
  }

  // Use only target members of unchanged packages. Uninstalled packages and
  // obsolete paths never enter the new tree, even on a version downgrade.
  const missing = packages.filter(p => !available.has(p.sha256));
  console.log(group, '复用', packages.length - missing.length, '个包，新增或更换', missing.length, '个包');
  for (let offset = 0; offset < missing.length; offset += 40) {
    const batch = missing.slice(offset, offset + 40);
    await download(batch, work, process.env.LAOH_VENDOR_DIR,
      group + ' ' + (offset + 1) + '–' + (offset + batch.length) + '/' + missing.length);
  }
  fs.mkdirSync(dest);
  for (const item of packages) {
    const source = available.get(item.sha256);
    if (!source) {
      extractPackage(item, dest, work, root);
      continue;
    }
    const name = path.basename(item.url).split('_')[0];
    const entries = (root && selected[name]) || members(item);
    copyMembers(source, side, dest, entries, patched);
  }
  if (root) localizeLinks(dest);
  return false;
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

async function installMac({ stage, work, sources, files, patched }, mac) {
  const source = sources.find(s => xpraPackages(s, 'mac', files)[0]?.sha256 === mac.sha256);
  if (source) {
    console.log('复用 Xpra macOS');
    clone(path.join(source.dir, 'mac'), path.join(stage, 'mac'));
    restore(source, stage, 'overlay/mac/', patched);
    return;
  }
  await download([mac], work, process.env.LAOH_VENDOR_DIR);
  execFileSync('/usr/sbin/pkgutil', ['--check-signature', mac.file]);
  const extracted = path.join(work, 'xpra-package');
  run('/usr/sbin/pkgutil', ['--expand-full', mac.file, extracted]);
  fs.mkdirSync(path.join(stage, 'mac'));
  fs.renameSync(path.join(extracted, 'base.pkg/Payload/Applications/Xpra.app/Contents'),
    path.join(stage, 'mac/Contents'));
  run('/usr/bin/codesign', ['--verify', '--strict', path.join(stage, 'mac/Contents/Frameworks/libepoxy.0.dylib')]);
}

function applyRuntime({ stage, files, patched }, payload) {
  for (const file of files) {
    const name = installedPath(file);
    const target = path.join(stage, name);
    if (file.startsWith('overlay/') && (!name.endsWith('.py') || !fs.lstatSync(target).isFile()))
      throw new Error('Xpra 包和适配文件不匹配 ' + name);
    // An older install can supply a patched module, but not the upstream
    // version underneath it. Never save that patch as an original.
    if (!patched.has(name)) saveOriginal(stage, file);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.renameSync(path.join(payload, file), target);
  }
}

export async function prepareRuntime(manifest, runtimes, work, preferred) {
  const dest = path.join(runtimes, manifest.id);
  const marker = 'runtime.json';
  fs.mkdirSync(runtimes, { recursive: true });
  if (exists(dest)) {
    const saved = read(path.join(dest, marker));
    if (fs.lstatSync(dest).isSymbolicLink() || saved.id !== manifest.id ||
        saved.archive !== manifest.archive.sha256)
      throw new Error('已有运行目录和此安装器版本冲突，已保留原目录。');
    console.log('复用共享运行环境', manifest.id);
    return dest;
  }

  const { archive, xpra, debian, moltenVK } = manifest;
  const sources = runtimeSources(runtimes, preferred);
  const project = sources.find(s => s.receipt.archive === archive.sha256);
  const graphics = sources.find(s => s.versions.moltenVK.sha256 === moltenVK.sha256);
  const payload = path.join(work, 'project');
  const stage = path.join(work, 'runtime');
  fs.mkdirSync(stage);
  fs.mkdirSync(payload);
  const [mac, ...linux] = xpra.packages;
  const install = { stage, work, sources, patched: new Set() };
  let directories, reusedRoot;
  // The workspace is private. Preserve guest read and execute permissions.
  const previous = process.umask(0o022);
  try {
    if (project) {
      console.log('复用项目运行组件');
      copyRuntime(project, payload);
      install.files = project.receipt.files;
      directories = project.receipt.directories;
    } else {
      await download([archive], work, process.env.LAOH_RELEASE_DIR);
      run('/usr/bin/tar', ['-xf', archive.file, '--no-same-owner', '-C', payload]);
      const entries = fs.readdirSync(payload, { recursive: true });
      install.files = entries.filter(f => fs.lstatSync(path.join(payload, f)).isFile());
      directories = entries.filter(f => f.startsWith('root/') && fs.lstatSync(path.join(payload, f)).isDirectory());
    }
    reusedRoot = await installPackages(install, 'root', debian);
    for (const dir of directories) fs.mkdirSync(path.join(stage, installedPath(dir)), { recursive: true });
    if (fs.readlinkSync(path.join(stage, 'root/bin/sh')) !== 'dash') throw new Error('Debian /bin/sh 不匹配。');
  } finally {
    process.umask(previous);
  }

  await installMac(install, mac);
  await installPackages(install, 'linux', linux);
  applyRuntime(install, payload);
  const node = path.join(stage, 'bin/node');
  const license = process.env.LAOH_NODE_RUNTIME ? path.join(process.env.LAOH_NODE_RUNTIME, 'licenses/node.txt')
    : path.resolve(process.execPath, '../../LICENSE');
  fs.copyFileSync(process.execPath, node, fs.constants.COPYFILE_FICLONE);
  fs.copyFileSync(license, path.join(stage, 'licenses/node.txt'));
  if (graphics) {
    console.log('复用 MoltenVK');
    for (const name of ['Frameworks/libMoltenVK.dylib', 'licenses/molten-vk.txt'])
      fs.copyFileSync(path.join(graphics.dir, name), path.join(stage, name), fs.constants.COPYFILE_FICLONE);
  } else {
    await download([moltenVK], work, process.env.LAOH_VENDOR_DIR, 'MoltenVK');
    installGraphics(stage, moltenVK, work);
  }
  if (!project) {
    for (const program of ['hl', 'hl-gpu', 'windows.dylib', 'notifications.dylib', 'media.dylib'])
      run('/usr/bin/codesign', ['--verify', '--strict', path.join(stage, 'bin', program)]);
  }
  if (!reusedRoot) buildDesktopCaches(stage, work);
  const nodeFile = execFileSync('/usr/bin/stat', ['-f', '%d:%i:%z:%Fm:%Fc:%u:%OLp', node], { encoding: 'utf8' }).trim();
  fs.writeFileSync(path.join(stage, marker), JSON.stringify({
    id: manifest.id, archive: archive.sha256, nodeFile, debian: debian.map(item => item.sha256),
    files: install.files, directories,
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
