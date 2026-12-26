#!/bin/zsh -f
# Exercise the packaged CLI in an empty home. No GUI, account or user clipboard.
set -euo pipefail
umask 077
if (( $# != 2 )); then
  print -u2 '用法  ./tests/verify-install.zsh <发布附件目录> <官方 ARM64 deb>'
  exit 2
fi
release=${1:A}
deb=${2:A}
work=$(/usr/bin/mktemp -d "$(/usr/bin/getconf DARWIN_USER_TEMP_DIR)laoh-test.XXXXXXXX")
trap '/usr/bin/trash "$work"' EXIT
bundles=("$release"/linux-app-on-hl-*-macos-arm64.zip(N))
(( ${#bundles} == 1 )) || { print -u2 '需要一份 CLI 安装器 zip'; exit 1; }
/usr/bin/ditto -x -k "$bundles[1]" "$work"
installer="$work/${bundles[1]:t:r}/install.zsh"
[[ ! -e "${installer:h}/profile" ]]
app_field() {
  /usr/bin/plutil -extract "$2" raw -o - "$1/Contents/Info.plist"
}
testhome="$work/new home"
apps="$testhome/Applications"
base="$testhome/Library/Application Support/Linux App on HL"
mkdir -p "$apps"
export LAOH_RELEASE_DIR="$release"
run_installer() {
  HOME="$testhome" "$installer" "$@"
}

# Reject unrecognized inputs without fetching anything.
run_installer --prune
[[ ! -e "$base" ]]
print invalid > "$work/unsupported.deb"
if run_installer "$work/unsupported.deb"; then exit 1; fi
[[ ! -d "$base/Runtimes" ]]
digest=$(/usr/bin/shasum -a 256 < "$deb")
url=$(/usr/bin/plutil -extract "profiles.${digest%% *}.url" raw -o - "${installer:h}/release.json")
mkdir "$work/profiles"
print invalid > "$work/profiles/${url:t}"
if LAOH_RELEASE_DIR="$work/profiles" run_installer "$deb"; then exit 1; fi
[[ ! -d "$base/Runtimes" ]]
cp "$release/${url:t}" "$work/profiles/${url:t}"
run_installer "$deb"
installed=("$apps"/*.app(N))
(( ${#installed} == 1 ))
app=$installed[1]
profile=$(app_field "$app" LAOHProfile)
bundle=$(app_field "$app" CFBundleIdentifier)
data="$base/Apps/$profile"
[[ -x "$app/Contents/MacOS/$(app_field "$app" CFBundleExecutable)" && ! -e "$data" ]]
id=$(app_field "$app" LAOHRuntime)
runtime="$base/Runtimes/$id"
[[ "$runtime/runtime.json" -ef "$app/Contents/Resources/runtime.json" ]]
"$runtime/bin/node" "${0:A:h}/verify-upgrade.mjs" "${installer:h}" "$runtime" "$work"
"$runtime/bin/node" "${0:A:h}/verify-fonts.mjs" "$runtime"
"${0:A:h}/verify-portal.zsh" "$runtime"
[[ ! -e "$runtime/profile" && -d "$app/Contents/Resources/program" ]]
[[ -f "$app/Contents/Resources/profile/session.mjs" ]]
roles=$(/usr/bin/plutil -extract processRoles json -o - "$app/Contents/Resources/profile/profile.json")
if [[ "$roles" == *'"GPU"'* ]]; then
  worker="$app/Contents/Helpers/$(app_field "$app" LAOHHelperPrefix)-GPU"
  [[ -x "$worker" ]]
  for library in libHLSurface.dylib libMoltenVK.dylib; do
    [[ "$app/Contents/Frameworks/$library" -ef "$runtime/Frameworks/$library" ]]
  done
  [[ "$app/Contents/Frameworks/libepoxy.0.dylib" -ef "$runtime/mac/Contents/Frameworks/libepoxy.0.dylib" ]]
  # Check the Mach-O load paths as well as the runtime links.
  dependencies=$(/usr/bin/dyld_info -load_commands "$worker")
  [[ "$dependencies" == *'@loader_path/../Frameworks/libMoltenVK.dylib'* &&
     "$dependencies" == *'@loader_path/../Frameworks/libepoxy.0.dylib'* &&
     "$dependencies" != *LC_RPATH* && "$dependencies" != *'/opt/homebrew/'* ]]
fi
/usr/bin/codesign --verify --deep --strict "$app"

# Same-version upgrade and customization need no package or download.
mkdir -p "$data" "$work/no-downloads" "$apps/Taken.app"
print 'preserve' > "$data/marker"
export LAOH_RELEASE_DIR="$work/no-downloads" LAOH_VENDOR_DIR="$work/no-downloads"
before=$(/usr/bin/stat -f '%i' "$app")
run_installer --upgrade "$profile"
[[ "$before" == "$(/usr/bin/stat -f '%i' "$app")" ]]
if run_installer "$deb" --name Taken; then exit 1; fi
[[ -d "$apps/Taken.app" && -d "$app" ]]
label="示例 & Tools"
process_name=Workbench
cp "$app/Contents/Resources/AppIcon.icns" "$work/custom.icns"
run_installer "$deb" --name "$label" --process-name "$process_name" --icon "$work/custom.icns"
current="$apps/$label.app"
exe="$current/Contents/MacOS/$process_name"
[[ -x "$exe" && ! -e "$app" && "$runtime/runtime.json" -ef "$current/Contents/Resources/runtime.json" ]]
[[ "$(app_field "$current" CFBundleDisplayName)" == "$label" && "$(app_field "$current" CFBundleName)" == "$label" ]]
mac="$runtime/mac/Contents"
lib="$mac/Resources/lib"
for check in verify-window-titles verify-display-layout; do
  PYTHONHOME="$mac/Resources" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$runtime/share:$lib:$lib/python/lib-dynload:$lib/python/site-packages.zip:$lib/python" \
    XPRA_BUNDLE_CONTENTS="$mac" XPRA_RESOURCES_DIR="$mac/Resources" XPRA_APP_DIR="$mac" \
    "$mac/Frameworks/bin/Python" "${0:A:h}/$check.py" "$current"
done
[[ "$(app_field "$current" CFBundleExecutable)" == "$process_name" && "$(app_field "$current" CFBundleIdentifier)" == "$bundle" ]]
[[ "$(app_field "$current" LAOHProfile)" == "$profile" && "$(<"$data/marker")" == preserve ]]
cmp "$work/custom.icns" "$current/Contents/Resources/AppIcon.icns"
# Keep the runtime while a moved app holds a live reference, even though
# the original location in the installation receipt is now vacant.
mkdir -p "$work/moved/apps"
relocated="$work/moved/apps/$label.app"
mv "$current" "$relocated"
run_installer --prune
[[ -f "$runtime/bin/hl" ]]
exe="$relocated/Contents/MacOS/$process_name"
[[ "$relocated/Contents/Frameworks/libz.1.dylib" -ef "$runtime/mac/Contents/Frameworks/libz.1.dylib" ]]

# Catch collisions in Xorg's keyboard cache, abstract sockets and cleanup.
observe_helpers() {
  local pid=$1 prefix=$2 session names
  # The named node process is a direct child of the chosen app, so a
  # matching process in another display session cannot satisfy the check.
  for attempt in {1..100}; do
    kill -0 "$pid" 2>/dev/null || return 1
    session=$(/usr/bin/pgrep -P "$pid" -x "$prefix-node" || true)
    if [[ -n "$session" ]]; then
      names=$(/bin/ps -ww -axo ppid=,comm= | /usr/bin/awk -v parent="$session" '
        $1 == parent { sub(/^[[:space:]]*[[:digit:]]+[[:space:]]+/, ""); print }
      ')
      if [[ "$names" == *"$label-Xorg"* && "$names" == *"$label-Xpra"* ]]; then
        print -r -- "$prefix-node / $label-Xorg / $label-Xpra"
        return 0
      fi
    fi
    /bin/sleep 0.1
  done
  return 1
}
prefix=$(app_field "$relocated" LAOHHelperPrefix)
[[ -n "$prefix" && "$label" == "$prefix"* ]]
LAOH_CHECK_HOME="$testhome" "$exe" --check-display >"$work/first.log" 2>&1 &
first=$!
LAOH_CHECK_HOME="$testhome" "$exe" --check-display >"$work/second.log" 2>&1 &
second=$!
observed=$(/bin/ps -p "$first" -o comm=)
helpers=$(observe_helpers "$first" "$prefix") || helpers=
status_one=0
status_two=0
wait "$first" || status_one=$?
wait "$second" || status_two=$?
cat "$work/first.log" "$work/second.log"
(( status_one == 0 && status_two == 0 ))
[[ "${observed:t}" == "$process_name" ]]
[[ -n "$helpers" ]] || { print -u2 '未观察到本次应用的具名子进程'; exit 1; }
print "已验证应用 $label，主进程 $process_name，子进程 $helpers"
print '安装、重装、数据保留、移动应用和并发离屏检查通过。'
