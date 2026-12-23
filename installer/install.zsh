#!/bin/zsh -f
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
setopt extendedglob
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset NODE_OPTIONS NODE_PATH CDPATH
dir=${0:A:h}
manifest="$dir/release.json"
base="$HOME/Library/Application Support/Linux App on HL"

if (( ! $# )) || [[ "$1" == --help || "$1" == -h ]]; then
  cat <<'USAGE'
Linux App on HL · Apple Silicon
  ./install.zsh <文件.deb> [--name "应用名称"] [--process-name MyApp] [--icon icon.png]
  ./install.zsh --prune

仅支持本次 Release 列出的 ARM64 deb。根据本地校验结果自动下载对应适配包。
--name 设置 App、菜单名和子进程前缀。--process-name 设置 Mac 主进程名。图标可用 .icns 或正方形 .png。
默认安装到 ~/Applications。移到 /Applications 后可原地更新，重装保留用户数据。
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

if [[ "$1" != --prune ]]; then
  [[ -f "$1" ]] || fail "请把官方 ARM64 .deb 的路径作为第一个参数。"
  print '正在检查本地安装包，不上传文件。'
  LAOH_PACKAGE_SHA256=$(digest "$1")
  field "$manifest" "profiles.$LAOH_PACKAGE_SHA256.sha256" >/dev/null 2>&1 ||
    fail "此安装包未经适配或校验未通过。请核对本次 Release 支持的版本和架构。"
  export LAOH_PACKAGE_SHA256
elif (( $# != 1 )); then
  fail "--prune 无需其他参数。"
elif [[ ! -d "$base/Runtimes" ]]; then
  print "当前用户没有已安装的运行环境。"
  exit 0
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
node="$base/Runtimes/$id/bin/node"
if [[ ! -d "$base/Runtimes/$id" ]]; then
  url=$(field "$manifest" node.url)
  archive="$work/${url:t}"
  print "正在准备 Node.js 运行组件…"
  if [[ -n "${LAOH_VENDOR_DIR:-}" ]]; then
    archive="${LAOH_VENDOR_DIR:A}/${url:t}"
  else
    /usr/bin/curl -q --fail --location --proto '=https' --proto-redir '=https' --retry 3 --retry-all-errors \
      --connect-timeout 20 --speed-limit 1024 --speed-time 60 --progress-bar -o "$archive" "$url"
  fi
  [[ "$(digest "$archive")" == "$(field "$manifest" node.sha256)" ]] || fail "Node.js 下载校验失败。"
  folder="${url:t:r:r}"
  /usr/bin/tar -xf "$archive" -C "$work" "$folder/bin/node" "$folder/LICENSE"
  node="$work/$folder/bin/node"
fi
[[ -f "$node" && ! -L "$node" && "$(digest "$node")" == "$(field "$manifest" node.binarySha256)" ]] ||
  fail "共享 Node.js 组件缺失或校验失败，已停止安装。"
/usr/bin/codesign --verify --strict "$node"
if [[ "$1" == --prune && "$node" == "$base/Runtimes/"* ]]; then
  # Running the maintenance command inside the runtime would pin it via lsof.
  /bin/cp -c "$node" "$work/node"
  node="$work/node"
fi
"$node" "$dir/install.mjs" "$work" "$@"
