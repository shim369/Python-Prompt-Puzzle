#!/usr/bin/env bash
# Fails when the templates define a resource type that is not listed here.
# Running costs must stay at zero, so check the price before adding one (infra/README.md).
set -euo pipefail
cd "$(dirname "$0")"

allowed='Microsoft.App/containerApps
Microsoft.App/containerApps/authConfigs
Microsoft.App/managedEnvironments
Microsoft.Authorization/roleAssignments
Microsoft.Consumption/budgets
Microsoft.Insights/components
Microsoft.ManagedIdentity/userAssignedIdentities
Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials
Microsoft.OperationalInsights/workspaces
Microsoft.Resources/deployments
Microsoft.Resources/resourceGroups'

out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
bicep build main.bicep --outfile "$out/main.json"
bicep build bootstrap.bicep --outfile "$out/bootstrap.json"
found=$(jq -r '.. | objects | select(has("type") and has("apiVersion")) | .type' "$out"/*.json | sort -u)
unexpected=$(comm -23 <(echo "$found") <(echo "$allowed" | sort -u))
if [ -n "$unexpected" ]; then
  echo "unexpected resource types: $unexpected" >&2
  exit 1
fi
echo "$found"
