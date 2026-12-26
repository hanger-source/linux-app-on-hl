#!/bin/zsh -f
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
setopt extendedglob
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset NODE_OPTIONS NODE_PATH CDPATH LAOH_PACKAGE_SHA256 LAOH_NODE_RUNTIME
dir=${0:A:h}
manifest="$dir/release.json"
base="$HOME/Library/Application Support/Linux App on HL"

if (( ! $# )) || [[ "$1" == --help || "$1" == -h ]]; then
  cat <<'USAGE'
Linux App on HL · Apple Silicon
  ./install.zsh <文件.deb> [--name "应用名称"] [--process-name MyApp] [--icon icon.png]
  ./install.zsh --upgrade <应用标识> [--name "应用名称"] [--process-name MyApp] [--icon icon.png]
  ./install.zsh --prune

仅支持本次 Release 列出的 ARM64 deb。根据本地校验结果自动下载对应适配包。
--name 设置 App、菜单名和子进程前缀。--process-name 设置 Mac 主进程名。图标可用 .icns 或正方形 .png。
默认安装到 ~/Applications。移到 /Applications 后可原地更新，重装保留用户数据。
--upgrade wechat 用已安装的微信升级运行环境和适配包。更换微信本体时请传入新的 .deb。
--prune 将不再被引用的运行版本移入废纸篓。
USAGE
  exit 0
fi
fail() { print -ru2 -- "$1"; exit 1; }
field() { /usr/bin/plutil -extract "$2" raw -o - "$1"; }
digest() {
  local output
  output=$(/usr/bin/shasum -a 256 < "$1") || return 1
  print -r -- "${output%% *}"
}
[[ "$EUID" != 0 ]] || fail "请使用普通用户安装，无需 sudo。"
[[ "$HOME" == /* && "$HOME" != *:* ]] || fail "主目录必须是没有冒号的绝对路径。"
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || fail "请在 Apple Silicon Mac 原生终端中运行。"
autoload -Uz is-at-least
is-at-least 27.2 "$(sw_vers -productVersion)" || fail "此版本需要 macOS 27.2 或更高版本。"
[[ -f "$manifest" ]] || fail "请使用 Release 的安装器压缩包。源码构建说明见 README。"

if [[ "$1" == --prune ]]; then
  (( $# == 1 )) || fail "--prune 无需其他参数。"
  [[ -d "$base/Runtimes" ]] || { print "当前用户没有已安装的运行环境。"; exit 0; }
elif [[ "$1" == --upgrade ]]; then
  [[ "${2:-}" =~ '^[a-z][a-z0-9-]{0,62}$' && -f "$base/Installations/$2.json" ]] ||
    fail "请提供已安装的应用标识，例如 --upgrade wechat。"
elif [[ ! -f "$1" ]]; then
  fail "请把官方 ARM64 .deb 的路径作为第一个参数。"
fi

id=$(field "$manifest" id)
[[ "$id" == [0-9][0-9a-z.-]## ]] || fail "运行版本无效。"
mkdir -p "$base"
lock="$base/.install.pid"
/usr/bin/shlock -f "$lock" -p $$ || fail "另一个安装器正在工作，或无法锁定安装目录。"
work=
cleanup_install() {
  if [[ -n "$work" && -d "$work" ]]; then /usr/bin/trash "$work" || print -ru2 "临时文件仍位于 $work"; fi
  if [[ -f "$lock" && "$(<"$lock")" == "$$" ]]; then /usr/bin/trash "$lock"; fi
}
trap cleanup_install EXIT
work=$(/usr/bin/mktemp -d "$(/usr/bin/getconf DARWIN_USER_TEMP_DIR)laoh-install.XXXXXXXX")
if [[ "$1" != --prune && "$1" != --upgrade ]]; then
  # Match and extract the same private snapshot. Never open the input twice.
  /bin/cp -c "${1:a}" "$work/application.deb"
  LAOH_PACKAGE_SHA256=$(digest "$work/application.deb")
  field "$manifest" "profiles.$LAOH_PACKAGE_SHA256.sha256" >/dev/null 2>&1 ||
    fail "此安装包未经适配或校验未通过。请核对本次 Release 支持的版本和架构。"
  export LAOH_PACKAGE_SHA256
fi

# Bootstrap from an installed, private runtime even when the new runtime ID
# differs. Record the identity of the verified binary when staging a runtime.
node=
binary=$(field "$manifest" node.binarySha256)
nodeArchive=$(field "$manifest" node.sha256)
preferred=
if [[ "$1" == --upgrade ]]; then
  preferred=$(field "$base/Installations/$2.json" runtime)
  [[ "$preferred" =~ '^[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{16}$' ]] || fail "安装记录的运行版本无效。"
fi
for runtime in "$base/Runtimes/$id" "$base/Runtimes/$preferred" "$base"/Runtimes/*(N/om); do
  marker="$runtime/runtime.json"
  candidate="$runtime/bin/node"
  [[ "${runtime:t}" =~ '^[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{16}$' &&
     -d "$runtime" && ! -L "$runtime" && -O "$runtime" && -f "$marker" && -O "$marker" && ! -L "$marker" &&
     ! -L "$runtime/versions.json" && ! -L "$runtime/bin" && -f "$candidate" && -x "$candidate" &&
     -O "$candidate" && ! -L "$candidate" ]] || continue
  [[ "$(field "$marker" id 2>/dev/null)" == "${runtime:t}" &&
     "$(field "$marker" archive 2>/dev/null)" =~ '^[a-f0-9]{64}$' &&
     "$(field "$runtime/versions.json" node.binarySha256 2>/dev/null)" == "$binary" &&
     "$(field "$runtime/versions.json" node.sha256 2>/dev/null)" == "$nodeArchive" ]] || continue
  stamp=$(field "$marker" nodeFile 2>/dev/null || true)
  if [[ -n "$stamp" ]]; then
    [[ "$stamp" == "$(/usr/bin/stat -f '%d:%i:%z:%Fm:%Fc:%u:%OLp' "$candidate")" ]] ||
      fail "本地 Node.js 文件已被更改，已停止安装。"
  else
    # Releases before file identities were recorded have no trusted stamp.
    [[ "$(digest "$candidate")" == "$binary" ]] || fail "本地 Node.js 组件与发布记录不符。"
  fi
  node="$candidate"
  export LAOH_NODE_RUNTIME="$runtime"
  print "复用 Node.js  ${runtime:t}"
  break
done
if [[ -z "$node" ]]; then
  url=$(field "$manifest" node.url)
  archive="$work/${url:t}"
  print "正在准备 Node.js 运行组件…"
  if [[ -n "${LAOH_VENDOR_DIR:-}" ]]; then
    archive="${LAOH_VENDOR_DIR:A}/${url:t}"
  else
    /usr/bin/curl -q --fail --location --proto '=https' --proto-redir '=https' --retry 3 --retry-all-errors \
      --connect-timeout 20 --speed-limit 1024 --speed-time 60 --progress-bar -o "$archive" "$url"
  fi
  [[ "$(digest "$archive")" == "$nodeArchive" ]] || fail "Node.js 下载校验失败。"
  folder="${url:t:r:r}"
  /usr/bin/tar -xf "$archive" -C "$work" "$folder/bin/node" "$folder/LICENSE"
  node="$work/$folder/bin/node"
  [[ -f "$node" && ! -L "$node" && "$(digest "$node")" == "$binary" ]] ||
    fail "共享 Node.js 组件缺失或校验失败，已停止安装。"
  /usr/bin/codesign --verify --strict "$node"
fi
if [[ "$1" == --prune && "$node" == "$base/Runtimes/"* ]]; then
  # Running the maintenance command inside the runtime would pin it via lsof.
  /bin/cp -c "$node" "$work/node"
  node="$work/node"
fi
"$node" "$dir/install.mjs" "$work" "$@"
