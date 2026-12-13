#!/usr/bin/env bash
# Wait until the lab realm answers. Keycloak takes tens of seconds to start.
set -euo pipefail
issuer="${LAB_OIDC_ISSUER:-http://127.0.0.1:47103/realms/lab}"
for _ in $(seq 1 90); do
  if curl -fsS "$issuer/.well-known/openid-configuration" >/dev/null 2>&1; then
    echo "idp ready: $issuer"
    exit 0
  fi
  sleep 2
done
echo "idp did not become ready: check 'docker compose -p dev-workflow-lab logs idp'" >&2
exit 1
