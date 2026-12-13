#!/usr/bin/env bash
# Print an access token for a lab user, for use as: export LAB_TOKEN=$(just token alice)
#
# Uses the OAuth "password" grant against the lab realm. That is acceptable for a throwaway
# lab user with a dev password, and it is NOT what a real CLI should do: real CLIs use the
# device authorization flow, so the password never touches the tool.
set -euo pipefail

user="${1:-}"
if [[ -z "$user" ]]; then
  echo "usage: get-token.sh <username>   (alice, bob, carol, dave, erin)" >&2
  exit 2
fi

issuer="${LAB_OIDC_ISSUER:-http://127.0.0.1:47103/realms/lab}"

curl -fsS -X POST "$issuer/protocol/openid-connect/token" \
  -d grant_type=password \
  -d client_id=lab-cli \
  -d "username=$user" \
  -d "password=${LAB_DEV_PASSWORD:-lab-dev}" |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])'
