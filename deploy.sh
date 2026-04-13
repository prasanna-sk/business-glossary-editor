#!/usr/bin/env bash
# ============================================================
# Deploy the Business Glossary Editor
#
# Runs bundle deploy, starts the app, and triggers source deployment.
# All values come from bootstrap output or databricks.yml.
#
# Usage:
#   ./deploy.sh --profile <cli-profile> [--var "key=value"] ...
#
# Example:
#   ./deploy.sh --profile my-workspace \
#     --var "warehouse_id=abc123" \
#     --var "hr_token=dapi..." \
#     --var "finance_token=dapi..." \
#     --var "ops_token=dapi..."
# ============================================================

set -euo pipefail

PROFILE=""
VARS=()

while [[ $# -gt 0 ]]; do
    case $1 in
        --profile) PROFILE="$2"; shift 2 ;;
        --var) VARS+=("--var" "$2"); shift 2 ;;
        *) echo "Unknown flag: $1"; exit 1 ;;
    esac
done

if [ -z "$PROFILE" ]; then
    echo "Usage: $0 --profile <cli-profile> [--var \"key=value\"] ..."
    exit 1
fi

# Read app name from databricks.yml
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME=$(python3 -c "
import re
with open('$SCRIPT_DIR/databricks.yml') as f:
    for line in f:
        m = re.match(r'\s+name:\s+\"?([^\"]+)\"?', line)
        if m:
            print(m.group(1).strip())
            break
")

if [ -z "$APP_NAME" ]; then
    echo "ERROR: Could not read app name from databricks.yml"
    exit 1
fi

echo "=== Deploying $APP_NAME ==="
echo "Profile: $PROFILE"
echo ""

# Step 1: Bundle deploy (uploads files + creates app resource)
echo "--- Step 1: Bundle deploy ---"
databricks bundle deploy --profile "$PROFILE" ${VARS[@]+"${VARS[@]}"}
echo ""

# Step 2: Get the source code path
USER=$(databricks current-user me --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('userName',''))")
SOURCE_PATH="/Workspace/Users/${USER}/.bundle/${APP_NAME}/dev/files/src"
echo "Source path: $SOURCE_PATH"
echo ""

# Step 3: Start app if not running
echo "--- Step 2: Starting app ---"
COMPUTE_STATE=$(databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('compute_status',{}).get('state',''))" || echo "")

if [ "$COMPUTE_STATE" = "ACTIVE" ]; then
    echo "✓ App compute already active"
elif [ "$COMPUTE_STATE" = "STARTING" ]; then
    echo "App compute is starting, waiting..."
else
    echo "Starting app compute..."
    databricks apps start "$APP_NAME" --profile "$PROFILE" --no-wait 2>/dev/null || true
fi

# Wait for compute to be active
for i in $(seq 1 30); do
    STATE=$(databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('compute_status',{}).get('state',''))")
    if [ "$STATE" = "ACTIVE" ]; then
        echo "✓ Compute active"
        break
    fi
    echo "  Waiting... ($STATE)"
    sleep 10
done
echo ""

# Step 4: Deploy source code
echo "--- Step 3: Deploying source code ---"
databricks apps deploy "$APP_NAME" --source-code-path "$SOURCE_PATH" --profile "$PROFILE" --no-wait

# Wait for deployment
for i in $(seq 1 30); do
    DEPLOY_STATE=$(databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); ad=d.get('active_deployment',d.get('pending_deployment',{})); print(ad.get('status',{}).get('state',''))")
    if [ "$DEPLOY_STATE" = "SUCCEEDED" ]; then
        echo "✓ Deployment succeeded"
        break
    elif [ "$DEPLOY_STATE" = "FAILED" ]; then
        echo "✗ Deployment failed"
        databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); ad=d.get('active_deployment',d.get('pending_deployment',{})); print(ad.get('status',{}).get('message',''))"
        exit 1
    fi
    echo "  Deploying... ($DEPLOY_STATE)"
    sleep 10
done

# Print URL
echo ""
URL=$(databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('url',''))")
echo "=== Deploy complete ==="
echo "App URL: $URL"
