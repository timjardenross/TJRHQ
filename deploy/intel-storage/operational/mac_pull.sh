#!/bin/bash
# SECOND BACKUP DESTINATION - PREPARED FOR APPROVAL. Not installed, not scheduled.
#
# Runs ON THE MAC. The Mac pulls; the server cannot reach into the Mac, so a compromised or lost server cannot delete these copies.
# The Mac keeps its OWN encrypted repository with its OWN password (never stored on the server), so recovery from the Mac needs
# neither the server nor the cloud drive.
#
# Needs, each approved first: restic on the Mac; a dedicated SSH key whose server-side entry is restricted to read-only transfer of
# one directory (command="/usr/bin/rrsync -ro <export dir>",restrict); a server job that places the latest matched set there.
#
#   PULL_HOST=<ssh alias>  PULL_REPO=<folder on the Mac>  PULL_PASSWORD_FILE=<file only on the Mac>  ./mac_pull.sh
set -euo pipefail
: "${PULL_HOST:?}" "${PULL_REPO:?}" "${PULL_PASSWORD_FILE:?}"
umask 077
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
rsync -a --timeout=120 "$PULL_HOST:" "$stage/set/"
[ -s "$stage/set/manifest.json" ] || { echo "refused: no manifest in what was pulled; nothing recorded"; exit 1; }
export RESTIC_REPOSITORY="$PULL_REPO" RESTIC_PASSWORD_FILE="$PULL_PASSWORD_FILE"
[ -f "$PULL_REPO/config" ] || restic init
(cd "$stage" && restic backup set --tag intel-pull)
# versioned, not a mirror: something deleted on the server stays recoverable here until these windows pass
restic forget --tag intel-pull --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune
restic check
free_gb=$(df -k "$PULL_REPO" | awk 'NR==2 {print int($4/1048576)}')
echo "pulled; repository $(du -sh "$PULL_REPO" | cut -f1); free on this disk ${free_gb} GB"
