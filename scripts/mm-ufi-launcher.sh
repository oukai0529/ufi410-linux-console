#!/bin/sh
# Optional Debian 12 compatibility build. The system package always wins
# after an upgrade or if either file differs from the install manifest.
set -eu
base=/usr/local/lib/ufi-manager
if [ -x "$base/ModemManager-ufi-uim1" ] &&
   sha256sum --status -c "$base/ModemManager-ufi-uim1.sha256"; then
    exec "$base/ModemManager-ufi-uim1" "$@"
fi
exec /usr/sbin/ModemManager "$@"
