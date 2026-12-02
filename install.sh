#!/usr/bin/env bash
set -euo pipefail

UUID="nothing-ear-3-ctl@local"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/${UUID}"
DEST_DIR="${HOME}/.local/share/gnome-shell/extensions/${UUID}"

echo "Compiling GSettings schema..."
glib-compile-schemas "${SRC_DIR}/schemas"

chmod +x "${SRC_DIR}/controller.py"

mkdir -p "$(dirname "${DEST_DIR}")"
if [ -L "${DEST_DIR}" ] || [ -e "${DEST_DIR}" ]; then
    rm -rf "${DEST_DIR}"
fi

ln -s "${SRC_DIR}" "${DEST_DIR}"
echo "Installed symlink: ${DEST_DIR} -> ${SRC_DIR}"

echo
echo "Next steps:"
echo "  1. Enable the extension:"
echo "       gnome-extensions enable ${UUID}"
echo "  2. If GNOME Shell does not pick up the newly installed extension immediately (Wayland),"
echo "     log out and log back in, then run:"
echo "       gnome-extensions enable ${UUID}"
echo "  3. You can also test the CLI directly anytime:"
echo "       ${SRC_DIR}/controller.py --status"
