#!/bin/zsh -f
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
(( $# == 1 )) || { print -u2 "用法  $0 <运行环境目录>"; exit 2; }
runtime=${1:A}
# hl maps Linux abstract sockets under TMPDIR. Keep the path within sun_path.
session=$(/usr/bin/mktemp -d "$(/usr/bin/getconf DARWIN_USER_TEMP_DIR)fp-XXXXXXXX")
trap '/usr/bin/trash "$session"' EXIT
mac="$runtime/mac/Contents"
lib="$mac/Resources/lib"
mkdir -m 700 "$session/mac-home"
/usr/bin/env -i HOME="$session/mac-home" TMPDIR="$session/" PATH=/usr/bin:/bin:/usr/sbin:/sbin \
  USER="$USER" LOGNAME="$USER" LANG=zh_CN.UTF-8 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
  GI_TYPELIB_PATH="$lib/girepository-1.0" XDG_DATA_DIRS="$mac/Resources/share" \
  XPRA_BUNDLE_CONTENTS="$mac" XPRA_RESOURCES_DIR="$mac/Resources" XPRA_APP_DIR="$mac" \
  PYTHONHOME="$mac/Resources" \
  PYTHONPATH="$runtime/share:$lib:$lib/python/lib-dynload:$lib/python/site-packages.zip:$lib/python" \
  "$mac/Frameworks/bin/Python" "${0:A:h}/verify-portal.py" "$runtime" "$session"
