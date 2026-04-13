#!/usr/bin/env bash
# ============================================================
# Business Glossary Editor — Bootstrap Script
#
# This script sets up everything needed to run the demo:
# 1. Creates a Serverless SQL Warehouse (or uses existing)
# 2. Creates 3 service principals + account-level groups
# 3. Generates PATs for each SP
# 4. Creates demo schemas, tables, tags, and grants
# 5. Outputs a config block to paste into src/app.py
#
# Prerequisites:
#   - Databricks CLI installed (https://docs.databricks.com/dev-tools/cli/install.html)
#   - Workspace admin access + ability to create service principals
#
# Usage:
#   ./bootstrap.sh --profile <cli-profile> [--catalog <catalog>] [--app-name <name>]
#   ./bootstrap.sh --host <workspace-url> [--catalog <catalog>] [--app-name <name>]
# ============================================================

set -euo pipefail

PROFILE=""
HOST=""
CATALOG="psk"
APP_NAME="business-glossary-editor"

usage() {
    echo "Usage:"
    echo "  $0 --profile <cli-profile> [--catalog <catalog>] [--app-name <name>]"
    echo "  $0 --host <workspace-url> [--catalog <catalog>] [--app-name <name>]"
    echo ""
    echo "  --profile     Databricks CLI profile name (use if already configured)"
    echo "  --host        Workspace URL (e.g., https://my-workspace.cloud.databricks.com)"
    echo "                Creates a temporary CLI profile and triggers browser login"
    echo "  --catalog     Unity Catalog catalog to use (default: psk)"
    echo "  --app-name    Databricks App name (default: business-glossary-editor)"
    echo ""
    echo "Either --profile or --host is required."
    exit 1
}

while [[ $# -gt 0 ]]; do
    case $1 in
        --profile) PROFILE="$2"; shift 2 ;;
        --host) HOST="$2"; shift 2 ;;
        --catalog) CATALOG="$2"; shift 2 ;;
        --app-name) APP_NAME="$2"; shift 2 ;;
        *) usage ;;
    esac
done

if [ -z "$PROFILE" ] && [ -z "$HOST" ]; then
    echo "ERROR: Either --profile or --host is required."
    echo ""
    usage
fi

# If --host is provided, create a profile and authenticate
if [ -n "$HOST" ] && [ -z "$PROFILE" ]; then
    HOST="${HOST%/}"
    # Generate a profile name from the host
    PROFILE="bge-$(echo "$HOST" | sed 's|https://||' | sed 's|\..*||' | tr '[:upper:]' '[:lower:]')"
    echo "Creating CLI profile '$PROFILE' for $HOST..."
    echo ""

    # Configure the profile
    databricks configure --profile "$PROFILE" --host "$HOST" 2>/dev/null || true

    # Trigger browser-based OAuth login
    echo "Opening browser for authentication..."
    databricks auth login --profile "$PROFILE"

    echo ""
    echo "✓ Profile '$PROFILE' created and authenticated"
    echo "  (You can reuse this profile later with: --profile $PROFILE)"
    echo ""
fi

# Resolve host from profile if not set via --host
if [ -z "$HOST" ]; then
    HOST=$(grep -A5 "\[$PROFILE\]" ~/.databrickscfg 2>/dev/null | grep host | head -1 | awk '{print $NF}' || true)
    if [ -z "$HOST" ]; then
        echo "ERROR: Could not determine host from profile '$PROFILE'. Ensure ~/.databrickscfg has a [$PROFILE] section."
        exit 1
    fi
fi
HOST="${HOST%/}"

echo "=== Business Glossary Editor — Bootstrap ==="
echo "Host:     $HOST"
echo "Profile:  $PROFILE"
echo "Catalog:  $CATALOG"
echo "App Name: $APP_NAME"
echo ""

# --- Token ---
get_token() {
    databricks auth token --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])"
}

TOKEN=$(get_token)
if [ -z "$TOKEN" ]; then
    echo "ERROR: Could not get token. Run: databricks auth login --profile $PROFILE"
    exit 1
fi
echo "✓ Token obtained"
echo ""

# ============================================================
# Step 1: Create or find a SQL Warehouse
# ============================================================
echo "--- Step 1: SQL Warehouse ---"

WAREHOUSE_ID=$(BGE_HOST="$HOST" BGE_TOKEN="$TOKEN" BGE_APP_NAME="$APP_NAME" python3 << 'PYEOF'
import json, urllib.request, os

HOST = os.environ["BGE_HOST"]
TOKEN = os.environ["BGE_TOKEN"]
APP_NAME = os.environ["BGE_APP_NAME"]

# List existing warehouses
req = urllib.request.Request(
    f"{HOST}/api/2.0/sql/warehouses",
    headers={"Authorization": f"Bearer {TOKEN}"},
)
with urllib.request.urlopen(req, timeout=30) as resp:
    data = json.loads(resp.read())

warehouses = data.get("warehouses", [])

# Prefer: serverless > pro > any; prefer running > stopped
best = None
best_score = -1
for wh in warehouses:
    wh_type = wh.get("warehouse_type", "").upper()
    state = wh.get("state", "").upper()
    serverless = wh.get("enable_serverless_compute", False)
    score = 0
    if serverless:
        score += 10
    if "PRO" in wh_type:
        score += 5
    if state == "RUNNING":
        score += 20
    elif state == "STOPPED":
        score += 10
    if score > best_score:
        best = wh
        best_score = score

if best:
    print(best["id"])
else:
    # Create a new serverless warehouse
    payload = json.dumps({
        "name": APP_NAME,
        "cluster_size": "2X-Small",
        "auto_stop_mins": 10,
        "warehouse_type": "PRO",
        "enable_serverless_compute": True,
    }).encode()
    req = urllib.request.Request(
        f"{HOST}/api/2.0/sql/warehouses",
        data=payload,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read())
        print(result.get("id", ""))
PYEOF
)

if [ -z "$WAREHOUSE_ID" ]; then
    echo "ERROR: Could not find or create a SQL warehouse"
    exit 1
fi
echo "✓ SQL Warehouse: $WAREHOUSE_ID"
echo ""

# ============================================================
# Step 2: Create Service Principals + Groups + PATs
# ============================================================
echo "--- Step 2: Service Principals & Groups ---"

# This step creates 3 SPs, 3 groups, adds SPs to groups, and generates PATs.
# It outputs the config values for app.py.

SP_CONFIG=$(BGE_HOST="$HOST" BGE_TOKEN="$TOKEN" BGE_WAREHOUSE="$WAREHOUSE_ID" BGE_CATALOG="$CATALOG" python3 << 'PYEOF'
import json, urllib.request, sys, time, os
from urllib.parse import quote

HOST = os.environ["BGE_HOST"]
TOKEN = os.environ["BGE_TOKEN"]
WAREHOUSE = os.environ["BGE_WAREHOUSE"]
CATALOG = os.environ["BGE_CATALOG"]

PERSONAS = [
    {"name": "bge-hr-steward", "display": "Data Steward (HR)", "schema": "hr_metadata_demo", "domain": "Human Resources", "domain_tag": "human_resources"},
    {"name": "bge-finance-steward", "display": "Data Steward (Finance)", "schema": "finance_metadata_demo", "domain": "Finance", "domain_tag": "finance"},
    {"name": "bge-ops-steward", "display": "Data Steward (Operations)", "schema": "ops_metadata_demo", "domain": "Operations", "domain_tag": "operations"},
]

def api(method, path, body=None):
    url = f"{HOST}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        return {"error": body, "status": e.code}

def run_sql(stmt):
    resp = api("POST", "/api/2.0/sql/statements", {
        "warehouse_id": WAREHOUSE, "statement": stmt, "wait_timeout": "30s",
    })
    state = resp.get("status", {}).get("state", "UNKNOWN")
    return state in ("SUCCEEDED", "CLOSED")

results = []

for p in PERSONAS:
    sp_name = p["name"]

    # Check if SP already exists
    existing = api("GET", f"/api/2.0/preview/scim/v2/ServicePrincipals?filter={quote(f'displayName eq \"{sp_name}\"')}")
    sps = existing.get("Resources", [])

    if sps:
        sp = sps[0]
        sp_id = sp["id"]
        app_id = sp.get("applicationId", sp.get("externalId", ""))
        print(f"  SP '{sp_name}' already exists (id={sp_id})", file=sys.stderr)
    else:
        resp = api("POST", "/api/2.0/preview/scim/v2/ServicePrincipals", {
            "displayName": sp_name,
            "entitlements": [{"value": "workspace-access"}],
        })
        if "error" in resp:
            print(f"  ✗ Failed to create SP '{sp_name}': {resp['error']}", file=sys.stderr)
            sp_id = ""
            app_id = ""
        else:
            sp_id = resp.get("id", "")
            app_id = resp.get("applicationId", resp.get("externalId", ""))
            print(f"  ✓ Created SP '{sp_name}' (id={sp_id})", file=sys.stderr)

    # Grant token usage
    if app_id:
        api("PATCH", "/api/2.0/permissions/authorization/tokens", {
            "access_control_list": [
                {"service_principal_name": app_id, "permission_level": "CAN_USE"}
            ]
        })

    # Grant UC permissions directly to the SP (not via group)
    if app_id:
        schema = p["schema"]
        grants = [
            f"GRANT USE CATALOG ON CATALOG {CATALOG} TO `{app_id}`",
            f"GRANT USE SCHEMA ON SCHEMA {CATALOG}.{schema} TO `{app_id}`",
            f"GRANT SELECT, MODIFY ON SCHEMA {CATALOG}.{schema} TO `{app_id}`",
            f"GRANT APPLY TAG ON SCHEMA {CATALOG}.{schema} TO `{app_id}`",
            f"GRANT USE SCHEMA ON SCHEMA {CATALOG}.business_glossary_audit TO `{app_id}`",
            f"GRANT SELECT, MODIFY ON SCHEMA {CATALOG}.business_glossary_audit TO `{app_id}`",
        ]
        all_ok = True
        for g in grants:
            if not run_sql(g):
                all_ok = False
                print(f"  ✗ Grant failed: {g[:70]}", file=sys.stderr)
        if all_ok:
            print(f"  ✓ Granted UC permissions to SP '{sp_name}' on {CATALOG}.{schema}", file=sys.stderr)

    # Generate PAT
    pat = ""
    if app_id:
        resp = api("POST", "/api/2.0/token-management/on-behalf-of/tokens", {
            "application_id": app_id,
            "comment": f"Business Glossary Editor - {p['display']}",
            "lifetime_seconds": 7776000,
        })
        pat = resp.get("token_value", "")
        if pat:
            print(f"  ✓ Generated PAT for '{sp_name}'", file=sys.stderr)
        else:
            print(f"  ✗ Failed to generate PAT: {resp}", file=sys.stderr)

    results.append({
        "display": p["display"],
        "sp_name": sp_name,
        "sp_id": sp_id,
        "app_id": app_id,
        "domain": p["domain"],
        "domain_tag": p["domain_tag"],
        "pat": pat,
    })
    time.sleep(0.3)

# Output as JSON for the parent script
print(json.dumps(results))
PYEOF
)

echo ""

# ============================================================
# Step 3: Run demo SQL setup
# ============================================================
echo "--- Step 3: Demo Data Setup ---"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SQL_FILE="$SCRIPT_DIR/setup_demo.sql"

if [ ! -f "$SQL_FILE" ]; then
    echo "ERROR: $SQL_FILE not found"
    exit 1
fi

BGE_HOST="$HOST" BGE_TOKEN="$TOKEN" BGE_WAREHOUSE="$WAREHOUSE_ID" BGE_CATALOG="$CATALOG" BGE_SQL_FILE="$SQL_FILE" python3 << 'PYEOF'
import json, urllib.request, time, os

HOST = os.environ["BGE_HOST"]
WAREHOUSE_ID = os.environ["BGE_WAREHOUSE"]
TOKEN = os.environ["BGE_TOKEN"]
CATALOG = os.environ["BGE_CATALOG"]
SQL_FILE = os.environ["BGE_SQL_FILE"]

with open(SQL_FILE, "r") as f:
    content = f.read()

# Substitute catalog name
content = content.replace("psk.", f"{CATALOG}.")
content = content.replace("ON CATALOG psk", f"ON CATALOG {CATALOG}")

# Remove comment-only lines
lines = [l for l in content.split("\n") if not l.strip().startswith("--")]
content = "\n".join(lines)
statements = [s.strip() for s in content.split(";") if s.strip()]

print(f"Executing {len(statements)} SQL statements...\n")
success = 0
failed = 0
for i, stmt in enumerate(statements, 1):
    first_line = stmt.strip().split("\n")[0][:80]
    print(f"[{i}/{len(statements)}] {first_line}")
    payload = json.dumps({"warehouse_id": WAREHOUSE_ID, "statement": stmt, "wait_timeout": "30s"}).encode()
    req = urllib.request.Request(f"{HOST}/api/2.0/sql/statements", data=payload,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
            state = data.get("status", {}).get("state", "UNKNOWN")
            if state in ("SUCCEEDED", "CLOSED"):
                print(f"  ✓ {state}")
                success += 1
            else:
                err = data.get("status", {}).get("error", {}).get("message", "")
                print(f"  ✗ {state}: {err}")
                failed += 1
    except Exception as e:
        print(f"  ✗ ERROR: {e}")
        failed += 1
    time.sleep(0.2)

print(f"\nSQL: {success} succeeded, {failed} failed out of {len(statements)} statements.")
PYEOF

echo ""

# ============================================================
# Step 4: Output configuration
# ============================================================
echo "--- Step 4: Configuration ---"
echo ""

# Update databricks.yml with the app name (both bundle name and app resource name)
DABS_FILE="$SCRIPT_DIR/../databricks.yml"
if [ -f "$DABS_FILE" ]; then
    BGE_DABS_FILE="$DABS_FILE" BGE_APP_NAME="$APP_NAME" python3 << 'PYEOF'
import re, os
dabs_file = os.environ["BGE_DABS_FILE"]
app_name = os.environ["BGE_APP_NAME"]
with open(dabs_file, "r") as f:
    content = f.read()
# Update bundle name (line 2)
content = re.sub(r'(bundle:\n  name: )(\S+)', rf'\g<1>{app_name}', content)
# Update app resource name (indented name: "...")
content = re.sub(r'(      name: ")[^"]+(")', rf'\g<1>{app_name}\2', content)
with open(dabs_file, "w") as f:
    f.write(content)
PYEOF
    echo "✓ Updated databricks.yml — bundle name and app name: $APP_NAME"
fi

# ============================================================
# Step 5: Deploy the app
# ============================================================
echo "--- Step 5: Deploying app ---"
echo ""

"$SCRIPT_DIR/../deploy.sh" --profile "$PROFILE"

echo ""

# ============================================================
# Step 6: Store secrets and configure app resources
# ============================================================
echo "--- Step 6: Configuring secrets ---"

BGE_SP_CONFIG="$SP_CONFIG" BGE_HOST="$HOST" BGE_TOKEN="$TOKEN" BGE_WAREHOUSE="$WAREHOUSE_ID" BGE_APP_NAME="$APP_NAME" python3 << 'PYEOF'
import json, urllib.request, os, sys

HOST = os.environ["BGE_HOST"]
TOKEN = os.environ["BGE_TOKEN"]
WAREHOUSE = os.environ["BGE_WAREHOUSE"]
APP_NAME = os.environ["BGE_APP_NAME"]
config = json.loads(os.environ["BGE_SP_CONFIG"])

def api(method, path, body=None):
    url = f"{HOST}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode(), "status": e.code}

# Create secret scope (ignore if already exists)
scope = APP_NAME
api("POST", "/api/2.0/secrets/scopes/create", {"scope": scope})

# Store PATs as secrets
token_map = {"HR": "hr-token", "Finance": "finance-token", "Operations": "ops-token"}
for c in config:
    for label, secret_key in token_map.items():
        if label in c["display"] and c.get("pat"):
            api("POST", "/api/2.0/secrets/put", {
                "scope": scope, "key": secret_key, "string_value": c["pat"],
            })
            print(f"  ✓ Stored secret: {scope}/{secret_key}", file=sys.stderr)

# Configure app resources to reference secrets + warehouse
api("PATCH", f"/api/2.0/apps/{APP_NAME}", {
    "resources": [
        {"name": "sql-warehouse", "sql_warehouse": {"id": WAREHOUSE, "permission": "CAN_USE"}},
        {"name": "hr-token", "secret": {"key": "hr-token", "scope": scope, "permission": "READ"}},
        {"name": "finance-token", "secret": {"key": "finance-token", "scope": scope, "permission": "READ"}},
        {"name": "ops-token", "secret": {"key": "ops-token", "scope": scope, "permission": "READ"}},
    ]
})
print(f"  ✓ Configured app resources with secrets", file=sys.stderr)
PYEOF

echo ""

# Redeploy so the app picks up the new secret resources
echo "--- Step 7: Redeploying with secrets ---"
USER=$(databricks current-user me --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('userName',''))")
SOURCE_PATH="/Workspace/Users/${USER}/.bundle/${APP_NAME}/dev/files/src"
databricks apps deploy "$APP_NAME" --source-code-path "$SOURCE_PATH" --profile "$PROFILE" --no-wait 2>/dev/null

# Wait for deployment
for i in $(seq 1 30); do
    DEPLOY_STATE=$(databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); ad=d.get('active_deployment',d.get('pending_deployment',{})); print(ad.get('status',{}).get('state',''))")
    if [ "$DEPLOY_STATE" = "SUCCEEDED" ]; then
        echo "  ✓ Redeployment succeeded"
        break
    elif [ "$DEPLOY_STATE" = "FAILED" ]; then
        echo "  ✗ Redeployment failed"
        break
    fi
    echo "  Deploying... ($DEPLOY_STATE)"
    sleep 10
done

URL=$(databricks apps get "$APP_NAME" --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('url',''))")

echo ""
echo "=== Bootstrap complete ==="
echo ""
echo "App URL: $URL"
echo ""
echo "To run locally, update src/app.py PERSONAS with these values:"
echo ""

BGE_SP_CONFIG="$SP_CONFIG" BGE_HOST="$HOST" BGE_WAREHOUSE="$WAREHOUSE_ID" python3 << 'PYEOF'
import json, os

config = json.loads(os.environ["BGE_SP_CONFIG"])
host = os.environ["BGE_HOST"]
warehouse = os.environ["BGE_WAREHOUSE"]

print(f'WORKSPACE_HOST = "{host}"')
print(f'WAREHOUSE_ID = "{warehouse}"')
print()
for c in config:
    token_env_map = {"Data Steward (HR)": "HR_TOKEN", "Data Steward (Finance)": "FINANCE_TOKEN", "Data Steward (Operations)": "OPS_TOKEN"}
    token_env = token_env_map.get(c["display"], "UNKNOWN_TOKEN")
    print(f'  {c["display"]}: token_env={token_env}, app_id={c["app_id"]}, pat={c["pat"][:20]}...')
PYEOF
