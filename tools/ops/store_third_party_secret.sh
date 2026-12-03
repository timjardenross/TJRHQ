#!/usr/bin/env bash
# Store one third-party API key in Infisical (/third-party-keys). Usage: store_third_party_secret.sh NAME [--replace]
# The value is typed at a hidden prompt (or piped on standard input); it is never an argument, never exported, never printed.
set -euo pipefail
cd /opt/starship-endeavour/platform-runtime
DOMAIN="http://127.0.0.1:8446/api"; PROJECT_ID="53c88035-a1eb-44b3-ab03-3d3a8899748c"; ENVIRONMENT="prod"
# shellcheck disable=SC1091
source ./.infisical-auth.env; source ./lib-infisical.sh
infisical_wait_ready; infisical_login
export DOMAIN PROJECT_ID ENVIRONMENT
exec python3 -I /opt/starship-endeavour/tools/ops/store_third_party_secret.py "$@"
