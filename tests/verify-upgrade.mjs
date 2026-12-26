// SPDX-License-Identifier: Apache-2.0
// Exercise package replacement using the real installed root, with only
// the new payload available. The fixture needs no network or Debian tools.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

const [installer, runtime, work] = process.argv.slice(2);
const load = file => import(pathToFileURL(path.join(installer, file)));
const { installPackages, read } = await load('runtime.mjs');
const { installedRuntime } = await load('upgrade.mjs');
const installed = installedRuntime(path.dirname(runtime), path.basename(runtime));
const manifest = read(path.join(installer, 'release.json'));
const keep = manifest.debian.find(pkg => path.basename(pkg.url).startsWith('libsoxr0_'));
const source = path.join(work, 'changed-package');
const stage = path.join(work, 'updated-files');
fs.mkdirSync(source);
fs.mkdirSync(stage);
const file = 'libtdb1_new_arm64.deb';
const tar = (...args) => execFileSync('/usr/bin/tar', args, { cwd: source });
fs.writeFileSync(path.join(source, 'new-file'), 'replacement');
tar('-cJf', 'data.tar.xz', 'new-file');
tar('--format=ar', '-cf', file, 'data.tar.xz');
const data = fs.readFileSync(path.join(source, file));
const replacement = { url: 'https://example.invalid/' + file, size: data.length,
  sha256: createHash('sha256').update(data).digest('hex') };
process.env.LAOH_VENDOR_DIR = source;
const install = { stage, work, sources: [installed], files: [], patched: new Set() };
const assemble = () => installPackages(install, 'root', [keep, replacement]);
fs.appendFileSync(path.join(source, file), 'broken');
await assert.rejects(assemble, /SHA-256/);
assert(!fs.existsSync(path.join(stage, 'root')));
fs.writeFileSync(path.join(source, file), data);
await assemble();
const root = path.join(stage, 'root');
const lib = 'usr/lib/aarch64-linux-gnu/libsoxr.so.0';
assert(fs.lstatSync(path.join(root, lib)).isSymbolicLink());
assert.deepEqual(fs.readFileSync(path.join(root, lib)), fs.readFileSync(path.join(runtime, 'root', lib)));
assert.equal(fs.readFileSync(path.join(root, 'new-file'), 'utf8'), 'replacement');
for (const obsolete of ['usr/share/doc/libtdb1', 'usr/share/doc/libwrap0']) {
  assert(fs.existsSync(path.join(runtime, 'root', obsolete)));
  assert(!fs.existsSync(path.join(root, obsolete)));
}
console.log('单包升级保留本地库，拒绝损坏的输入，清除被替换及移除的包。');
