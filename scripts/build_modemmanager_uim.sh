#!/bin/bash
# Optional Debian 12 arm64 build. Does not install, edit units or contact a modem.
# Give an original Debian source tarball and a new output file as arguments.
set -euo pipefail
[ "$#" -eq 2 ] || { echo "usage: $0 modemmanager_1.20.4.orig.tar.xz output-path" >&2; exit 2; }
src=$(realpath -- "$1")
out=$(realpath -m -- "$2")
here=$(cd -- "$(dirname -- "$0")" && pwd)
[ ! -e "$out" ] && [ ! -L "$out" ] || { echo "Choose a new output path" >&2; exit 1; }
[ "$(dpkg --print-architecture)" = arm64 ] || { echo "Use a Debian 12 arm64 builder" >&2; exit 1; }
[ "$(pkg-config --modversion qmi-glib)" = 1.32.2 ] || { echo "Expected libqmi 1.32.2" >&2; exit 1; }
echo "dd08087f84d0d78f84d9b7627eedfc3061ddf82ffbf68cbbbc1ee6fe6eb6ec46  $src" | sha256sum -c -
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
tar -xf "$src" -C "$build"
cd "$build"
tr -d '\r' < "$here/modemmanager-1.20.4-uim.patch" | patch -d modemmanager-1.20.4 -p1 --batch --fuzz=0
export CFLAGS="-O2 -D_FORTIFY_SOURCE=2 -fstack-protector-strong -ffile-prefix-map=$build=/build -Wformat -Werror=format-security"
export LDFLAGS="-Wl,-z,relro,-z,now"
meson setup --buildtype=plain --prefix=/usr --sysconfdir=/etc --libdir=lib/aarch64-linux-gnu \
    --libexecdir=libexec -Db_pie=true -Dtests=false -Dintrospection=false -Dman=false \
    -Dbash_completion=false -Dudevdir=/lib/udev -Dsystemdsystemunitdir=/lib/systemd/system \
    -Dpolkit=strict '-Ddist_version="1.20.4-ufi-uim1"' out modemmanager-1.20.4
ninja -C out src/ModemManager
strip -o ModemManager-ufi-uim1 out/src/ModemManager
patchelf --remove-rpath ModemManager-ufi-uim1
test -z "$(patchelf --print-rpath ModemManager-ufi-uim1)"
./ModemManager-ufi-uim1 --version
install -m 0755 ModemManager-ufi-uim1 "$out"
sha256sum "$out"
