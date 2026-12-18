#!/usr/bin/env bash
# Apply an intelligence routing file to a unit that has no Infisical wrapper, then exec the command.
#
# Why this exists (DB decision 3, 8 Dec 2026): run-with-infisical.sh and run-with-infisical-bot.sh source $INTEL_ROUTING_ENV
# after Infisical, which is how a routed unit reaches its router listener. delivery-reconciler takes SUPABASE_* from the repo
# .env (load_dotenv_files never overrides a variable already set) and has no wrapper, and a systemd EnvironmentFile= cannot load
# the routing file: its PYTHONPATH line uses shell expansion that systemd does not perform, so the caller shim would not load and
# the router would refuse every request. This helper applies the same file with the same loader (lib-infisical.sh).
#
# Stricter than the wrappers on purpose: it is only ever started by a routing drop-in, so a missing INTEL_ROUTING_ENV or a
# missing/unreadable file is an error (exit 1, the unit fails and alerts) rather than a silent fallback to hosted.
#
# Usage: INTEL_ROUTING_ENV=/etc/tjrhq/intel-routing-<group>.env run-with-intel-routing.sh <command> [args...]
set -euo pipefail

if [ -z "${INTEL_ROUTING_ENV:-}" ]; then
  echo "run-with-intel-routing.sh: INTEL_ROUTING_ENV is not set - refusing to start unrouted" >&2
  exit 1
fi
if [ ! -e "$INTEL_ROUTING_ENV" ]; then
  echo "run-with-intel-routing.sh: routing file ${INTEL_ROUTING_ENV} does not exist - refusing to start unrouted" >&2
  exit 1
fi
# shellcheck disable=SC1091
source "$(dirname "$0")/lib-infisical.sh"
intel_routing_apply || exit 1
exec "$@"
