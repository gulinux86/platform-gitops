#!/usr/bin/env bash
# fits-quota.sh <name> <app-gitops checkout>
#
# Fails when apps/<name>/, as written in the checkout, asks for more than the tenant's
# quota at maxReplicas plus the surge pod. Run before proposing the values: app-gitops'
# own checks do not know the quota, which lives here. A tenant that is not registered
# yet is measured against the default one.
#
# Needs helm and PyYAML (scripts/ci/install-tools.sh). Run from the repository root.
set -euo pipefail
NAME="$1" CHECKOUT="$2"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp -r tenants "$TMP/tenants"
REGISTRY="$TMP/tenants/registry/$NAME.yaml"
[ -e "$REGISTRY" ] || printf 'name: %s\nteam: unregistered\n' "$NAME" >"$REGISTRY"
helm template tenants "$TMP/tenants" --namespace argocd >"$TMP/tenants.yaml"
python3 scripts/ci/check_tenants.py "$CHECKOUT" "$TMP/tenants.yaml" --fits "$NAME"
