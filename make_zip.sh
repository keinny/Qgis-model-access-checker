#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
# Build access_checker-<version>.zip for plugins.qgis.org (plugin folder at the zip root).
set -e
cd "$(dirname "$0")"
VERSION=$(sed -n 's/^version=//p' access_checker/metadata.txt)
OUT="access_checker-$VERSION.zip"
rm -f "$OUT"
find access_checker -name __pycache__ -prune -exec rm -rf {} +
zip -rqX "$OUT" access_checker -x '*/__pycache__/*' '*.pyc' '*/.*' '*~' '*.bak'
echo "Wrote $OUT"
