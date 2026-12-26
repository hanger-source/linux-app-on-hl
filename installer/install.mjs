// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { download, exists, extractDeb, linkFrameworks, prepareRuntime, prune, read, run, trash } from './runtime.mjs';
import { clone, installedRuntime } from './upgrade.mjs';

const [work, input, ...options] = process.argv.slice(2);
const upgrade = input === '--upgrade' ? options.shift() : null;
const source = import.meta.dirname;
const profileDir = path.join(work, 'profile');
const manifest = read(path.join(source, 'release.json'));
const home = process.env.HOME;
const applications = path.join(home, 'Applications');
const base = path.join(home, 'Library/Application Support/Linux App on HL');
const installations = path.join(base, 'Installations');
const runtimes = path.join(base, 'Runtimes');
const text = (file, args) => execFileSync(file, args, { encoding: 'utf8' }).trim();
const field = (plist, key) => text('/usr/bin/plutil', ['-extract', key, 'raw', '-o', '-', plist]);

function nameOf(value, label) {
  if (!value || value !== value.trim() || value.startsWith('.') || value.endsWith('.app') ||
      /[\/:\p{Cc}\p{Cf}]/u.test(value) || Buffer.byteLength(value) > 120)
    throw new Error(label + '须为 1 至 120 字节的名称，不含路径、控制符或 .app 后缀。');
  return value;
}

function checkIdle(app) {
  const info = path.join(app, 'Contents/Info.plist');
  const exe = path.join(app, 'Contents/MacOS', nameOf(field(info, 'CFBundleExecutable'), '进程名'));
  const probe = spawnSync('/usr/sbin/lsof', ['-t', '--', exe], { encoding: 'utf8' });
  if (probe.status !== 1 || probe.stdout || probe.stderr)
    throw new Error('请先退出待更新的应用。无法确认原程序空闲，已保留原安装。');
}

function current(id) {
  if (!/^[a-z][a-z0-9-]{0,62}$/.test(id)) throw new Error('无效的应用标识。');
  const receipt = path.join(installations, id + '.json');
  const saved = exists(receipt) ? read(receipt) : null;
  const previous = installedApp(saved);
  const bundle = 'io.github.hanger-source.linux-app-on-hl.' + id;
  if (!previous) return { receipt, saved, bundle };
  const plist = path.join(previous, 'Contents/Info.plist');
  if (!fs.lstatSync(previous).isDirectory() || field(plist, 'CFBundleIdentifier') !== bundle ||
      field(plist, 'LAOHRuntime') !== saved.runtime || field(plist, 'LAOHProfile') !== id)
    throw new Error('原路径指向其他程序，已停止更新。');
  const resources = path.join(previous, 'Contents/Resources');
  const profile = read(path.join(resources, 'profile/profile.json'));
  if (profile.id !== id || (saved.package && saved.package !== profile.sha256))
    throw new Error('已安装的适配包与安装记录不匹配。');
  const prior = installedRuntime(runtimes, saved.runtime)?.receipt;
  return { receipt, saved, bundle, previous, resources, profile, prior,
    payload: saved.payload ?? prior?.profiles?.[profile.sha256],
    launcher: saved.launcher ?? prior?.launcher };
}

async function selectProfile(installed, digest, artifact) {
  if (installed.profile?.sha256 === digest && artifact.payload && installed.payload === artifact.payload) {
    console.log('复用已安装的适配包', installed.profile.id);
    return installed.profile;
  }
  await download([artifact], work, process.env.LAOH_RELEASE_DIR);
  fs.mkdirSync(profileDir);
  run('/usr/bin/tar', ['-xf', artifact.file, '--no-same-owner', '-C', profileDir]);
  const profile = read(path.join(profileDir, 'profile.json'));
  if (profile.sha256 !== digest || profile.id !== artifact.id ||
      profile.architecture !== 'arm64')
    throw new Error('适配包和本地安装包不匹配。');
  return profile;
}

function installedApp(saved) {
  if (!saved) return null;
  const filename = nameOf(saved.name, '应用名') + '.app';
  const local = path.join(applications, filename);
  const system = path.join('/Applications', filename);
  // Finder moves preserve the hard link. An unrelated same-name app, even
  // one installed by another macOS user, must never be adopted for updates.
  if (!/^\d+\.\d+\.\d+-[0-9a-f]{16}$/.test(saved.runtime)) throw new Error('安装记录的运行版本无效。');
  const stat = file => fs.lstatSync(file, { throwIfNoEntry: false, bigint: true });
  const expected = stat(path.join(runtimes, saved.runtime, 'runtime.json'));
  const found = stat(system)?.isDirectory() ? stat(path.join(system, 'Contents/Resources/runtime.json')) : null;
  const same = item => expected?.isFile() && item?.isFile() && expected.dev === item.dev && expected.ino === item.ino;
  if (same(found)) {
    if (exists(local)) throw new Error('两个应用程序目录都有同名应用，无法确定更新目标。');
    return system;
  }
  if (!exists(local)) return null;
  if (!same(stat(path.join(local, 'Contents/Resources/runtime.json'))))
    throw new Error('本机同名应用与安装记录不匹配，已停止更新。');
  return local;
}

function plan(profile, installed) {
  const { values } = parseArgs({ args: options, options: {
    name: { type: 'string' }, 'process-name': { type: 'string' }, icon: { type: 'string' },
  } });
  const { saved, previous, receipt, bundle } = installed;
  const name = nameOf(values.name ?? saved?.name ?? profile.defaultName, '应用名');
  const executable = nameOf(values['process-name'] ?? saved?.executable ?? profile.defaultExecutable, '进程名');
  const destination = path.join(previous ? path.dirname(previous) : applications, name + '.app');
  if (exists(destination) && (!previous || fs.realpathSync(destination) !== fs.realpathSync(previous)))
    throw new Error('已有同名应用，未覆盖。请用 --name 指定其他名称。');
  const icon = values.icon === undefined ? null : path.resolve(values.icon);
  if (icon && (!fs.statSync(icon).isFile() || !/\.(icns|png)$/i.test(icon)))
    throw new Error('图标必须是 .icns 或正方形 .png 文件。');
  return { name, executable, previous, destination, bundle, receipt, icon, profile,
    reuseProfile: installed.profile === profile };
}

function unpackDeb(profile) {
  const local = path.join(work, 'application.deb');
  run('/usr/bin/tar', ['-xf', local, '-C', work, 'control.tar.xz']);
  const control = text('/usr/bin/tar', ['-xOf', path.join(work, 'control.tar.xz'), './control']);
  for (const [header, expected] of [['Package', profile.package], ['Version', profile.version],
    ['Architecture', profile.architecture]]) {
    if (!control.split('\n').includes(header + ': ' + expected))
      throw new Error('安装包字段与适配包不符 ' + header);
  }
  console.log('正在提取', profile.package, profile.version, profile.architecture);
  const dir = path.join(work, 'payload');
  fs.mkdirSync(dir);
  extractDeb(local, dir, work, ['./' + profile.programDir, './' + profile.icon]);
  return path.join(dir, profile.programDir);
}

function prepareProgram(profile, installed) {
  let program;
  if (installed.profile?.sha256 === profile.sha256 && profile.programDir === installed.profile.programDir) {
    console.log('复用本机程序', profile.package, profile.version);
    program = path.join(work, 'program');
    clone(path.join(installed.resources, 'program'), program);
  } else {
    if (upgrade) throw new Error('程序目录已更改，请提供 ARM64 .deb。');
    program = unpackDeb(profile);
  }
  if (!fs.lstatSync(program).isDirectory()) throw new Error('应用程序目录无效。');
  for (const bin of profile.binaries) {
    const file = path.join(program, bin);
    if (!fs.statSync(file).isFile()) throw new Error('适配包内的程序入口无效。');
    fs.accessSync(file, fs.constants.X_OK);
  }
  return program;
}

function makeIcon(plan, dest) {
  const { icon, previous } = plan;
  if (!icon && previous) {
    fs.copyFileSync(path.join(previous, 'Contents/Resources/AppIcon.icns'), dest);
    return;
  }
  if (icon && icon.toLowerCase().endsWith('.icns')) {
    run('/usr/bin/iconutil', ['-c', 'iconset', '-o', path.join(work, 'check.iconset'), icon]);
    fs.copyFileSync(icon, dest);
    return;
  }
  if (icon) {
    const size = text('/usr/bin/sips', ['-g', 'pixelWidth', '-g', 'pixelHeight', '-g', 'format', icon]);
    const width = Number(/pixelWidth: (\d+)/.exec(size)?.[1]);
    const height = Number(/pixelHeight: (\d+)/.exec(size)?.[1]);
    if (!width || width !== height || !size.includes('format: png')) throw new Error('请使用正方形 PNG 图标。');
  }
  const sourceIcon = icon ?? path.join(work, 'payload', plan.profile.icon);
  const dir = path.join(work, 'AppIcon.iconset');
  fs.mkdirSync(dir);
  for (const size of [16, 32, 64, 128, 256, 512]) {
    const suffix = size === 64 ? '32x32@2x' : size + 'x' + size;
    const file = path.join(dir, 'icon_' + suffix + '.png');
    text('/usr/bin/sips', ['-Z', String(size), sourceIcon, '--out', file]);
  }
  run('/usr/bin/iconutil', ['-c', 'icns', '-o', dest, dir]);
}

function installHelpers(contents, runtime, { name, profile }) {
  // macOS derives the short process name from the executable at spawn.
  // Give each role a separate vnode. Hard links can report another role's
  // path via proc_pidpath, while APFS clones share the underlying data.
  const helpers = path.join(contents, 'Helpers');
  fs.mkdirSync(helpers);
  // The app and its descendants share one launcher. Only independently
  // started services need additional roles from the profile.
  const roles = ['node', 'app', ...profile.processRoles];
  if (roles.some(role => !/^[a-zA-Z0-9][a-zA-Z0-9._+-]{0,10}$/.test(role)) ||
      new Set(roles.map(role => role.toLowerCase())).size !== roles.length)
    throw new Error('适配包包含无效或重复的进程名。');
  // Keep the role visible within Darwin's 16-byte p_comm, even for a
  // multibyte display name. The long process title uses the full name.
  const limit = 16 - 1 - Math.max(...roles.map(role => role.length));
  let prefix = '';
  for (const ch of name) {
    if (Buffer.byteLength(prefix + ch) > limit) break;
    prefix += ch;
  }
  prefix = prefix.trimEnd();
  for (const role of roles) {
    const program = path.join(runtime, 'bin', role === 'node' ? 'node' : role === 'GPU' ? 'hl-gpu' : 'hl');
    run('/bin/cp', ['-c', program, path.join(helpers, prefix + '-' + role)]);
  }
  return prefix;
}

function assemble(app, plan, program, runtime) {
  const contents = path.join(app, 'Contents');
  const resources = path.join(contents, 'Resources');
  const executable = path.join(contents, 'MacOS', plan.executable);
  const info = path.join(contents, 'Info.plist');
  fs.mkdirSync(path.dirname(executable), { recursive: true });
  fs.mkdirSync(resources);
  fs.copyFileSync(path.join(source, 'launcher'), executable);
  fs.chmodSync(executable, 0o755);
  const metadata = {
    CFBundleIdentifier: plan.bundle, LAOHProfile: plan.profile.id, LAOHRuntime: manifest.id,
    LAOHHelperPrefix: installHelpers(contents, runtime, plan),
    CFBundleDisplayName: plan.name, CFBundleName: plan.name, CFBundleExecutable: plan.executable,
    CFBundlePackageType: 'APPL', CFBundleIconFile: 'AppIcon.icns', CFBundleInfoDictionaryVersion: '6.0',
    CFBundleShortVersionString: plan.profile.macVersion, CFBundleVersion: plan.profile.macBuild,
    CFBundleDevelopmentRegion: 'zh_CN', CFBundleLocalizations: ['zh_CN'], LSMinimumSystemVersion: '27.2',
    NSHighResolutionCapable: true, NSPrincipalClass: 'NSApplication',
  };
  if (plan.profile.nativeMedia === true) {
    metadata.NSCameraUsageDescription = `${plan.name} 在视频通话或预览时使用摄像头。`;
    metadata.NSMicrophoneUsageDescription = `${plan.name} 在录音和音视频通话时使用麦克风。`;
  }
  execFileSync('/usr/bin/plutil', ['-convert', 'xml1', '-o', info, '-'], { input: JSON.stringify(metadata) });
  fs.linkSync(path.join(runtime, 'runtime.json'), path.join(resources, 'runtime.json'));
  linkFrameworks(runtime, contents);
  if (plan.profile.processRoles.includes('GPU')) {
    for (const file of ['libHLSurface.dylib', 'libMoltenVK.dylib'])
      fs.linkSync(path.join(runtime, 'Frameworks', file), path.join(contents, 'Frameworks', file));
    for (const name of ['hl-surface', 'hl-vulkan']) {
      const src = path.join(runtime, name);
      fs.mkdirSync(path.join(resources, name));
      for (const file of fs.readdirSync(src))
        fs.linkSync(path.join(src, file), path.join(resources, name, file));
    }
  }
  // Profile-specific native code belongs inside the signed app. Never
  // replace shared frameworks or load Mac code from a guest data mount.
  if (plan.reuseProfile) clone(path.join(plan.previous, 'Contents/Resources/profile'), profileDir);
  for (const lib of plan.profile.hostLibraries ?? []) {
    if (typeof lib !== 'string' || !/^lib[A-Za-z0-9_+-]+\.dylib$/.test(lib))
      throw new Error('适配包中的 Mac 组件名称无效。');
    const file = plan.reuseProfile ? path.join(plan.previous, 'Contents/Frameworks', lib) :
      path.join(profileDir, 'macos', lib);
    const dest = path.join(contents, 'Frameworks', lib);
    if (!fs.lstatSync(file).isFile() || fs.lstatSync(dest, { throwIfNoEntry: false }))
      throw new Error('适配包中的 Mac 组件无效或同名组件已经存在。');
    if (plan.reuseProfile) fs.copyFileSync(file, dest, fs.constants.COPYFILE_FICLONE);
    else {
      run('/usr/bin/codesign', ['--verify', '--strict', file]);
      fs.renameSync(file, dest);
    }
  }
  fs.renameSync(profileDir, path.join(resources, 'profile'));
  fs.renameSync(program, path.join(resources, 'program'));
  makeIcon(plan, path.join(resources, 'AppIcon.icns'));
  run('/usr/bin/codesign', ['--force', '--sign', '-', app]);
  run('/usr/bin/codesign', ['--verify', '--deep', '--strict', app]);
  console.log('正在离屏检查显示、输入法和动态库，不登录，不共享剪贴板。');
  execFileSync(executable, ['--check-display'], {
    env: { PATH: process.env.PATH, HOME: home, LAOH_CHECK_HOME: home },
    stdio: 'inherit', timeout: 180000,
  });
}

function commit(stage, { previous, destination, name, executable, receipt, profile }) {
  fs.mkdirSync(installations, { recursive: true });
  const pending = path.join(work, 'installed.json');
  fs.writeFileSync(pending, JSON.stringify({
    name, executable, runtime: manifest.id, package: profile.sha256,
    payload: manifest.profiles[profile.sha256].payload, launcher: manifest.launcher,
  }) + '\n');
  if (previous) checkIdle(previous);
  const old = path.join(work, 'Previous.app');
  if (previous) fs.renameSync(previous, old);
  let installed = false;
  try {
    if (exists(destination)) throw new Error('安装期间目标位置出现了其他应用，已停止。');
    fs.renameSync(stage, destination);
    installed = true;
    fs.renameSync(pending, receipt);
  } catch (error) {
    if (installed) fs.renameSync(destination, stage);
    if (previous) fs.renameSync(old, previous);
    throw error;
  }
  console.log('安装完成', destination);
}

async function main() {
  if (input === '--prune' && !options.length) {
    const pinned = new Set();
    if (exists(installations)) {
      for (const file of fs.readdirSync(installations)) {
        if (!file.endsWith('.json')) continue;
        const saved = read(path.join(installations, file));
        if (installedApp(saved)) pinned.add(saved.runtime);
      }
    }
    return prune(runtimes, pinned);
  }
  const supplied = process.env.LAOH_PACKAGE_SHA256;
  const id = upgrade ?? manifest.profiles[supplied]?.id;
  if (!id) throw new Error('此版本未收录该安装包。');
  const installed = current(id);
  if (upgrade && !installed.previous) throw new Error('找不到已安装的应用 ' + id);
  const digest = upgrade ? installed.profile.sha256 : supplied;
  const artifact = manifest.profiles[digest];
  if (!artifact || artifact.id !== id)
    throw new Error('此版本不支持已安装的程序，请提供对应版本的 ARM64 .deb。');
  const profile = await selectProfile(installed, digest, artifact);
  const selection = plan(profile, installed);
  const { previous, name, executable, icon } = selection;
  const { saved } = installed;
  if (previous && selection.reuseProfile && manifest.id === saved.runtime &&
      installed.prior?.archive === manifest.archive.sha256 &&
      installed.launcher === manifest.launcher && !icon && name === saved.name && executable === saved.executable) {
    console.log('已是当前版本', name, manifest.id);
    return;
  }
  if (previous) {
    checkIdle(previous);
    fs.accessSync(path.dirname(previous), fs.constants.W_OK);
  }
  const program = prepareProgram(profile, installed);
  const runtime = await prepareRuntime(manifest, runtimes, work, saved?.runtime);
  // Launching AppKit from Darwin's private temporary directory triggers
  // sandbox extension diagnostics. Stage beside the destination instead.
  const directory = path.dirname(selection.destination);
  fs.mkdirSync(directory, { recursive: true });
  const stage = path.join(directory, '.laoh-' + randomUUID() + '.app');
  fs.mkdirSync(stage);
  try {
    assemble(stage, selection, program, runtime);
    commit(stage, selection);
  } finally {
    if (exists(stage)) trash(stage);
  }
}

try {
  await main();
} catch (error) {
  console.error('安装未完成。' + error.message);
  process.exitCode = 1;
}
