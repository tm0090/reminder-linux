#!/usr/bin/env bash
#
# Thin wrapper kept for convenience. All logic lives in install.sh.
# Usage: bash uninstall.sh [--purge]
#
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install.sh" --uninstall "$@"
