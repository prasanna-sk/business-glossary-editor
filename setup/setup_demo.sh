#!/usr/bin/env bash
# ============================================================
# Business Definition Editor — Demo Setup Script
# Executes setup_demo.sql against the workspace SQL warehouse.
# Requires: databricks CLI configured with profile fe-vm-psk-aws-usw2
# ============================================================

set -euo pipefail

PROFILE="fe-vm-psk-aws-usw2"
HOST="https://fe-vm-psk-aws-usw2.cloud.databricks.com"
WAREHOUSE_ID="579ef671f61f0c47"
SQL_FILE="$(dirname "$0")/setup_demo.sql"

# Get admin token from CLI
get_token() {
  databricks auth token --profile "$PROFILE" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])"
}

# Execute a single SQL statement via Statement Execution API
execute_sql() {
  local token="$1"
  local statement="$2"

  local response
  response=$(curl -s -X POST "${HOST}/api/2.0/sql/statements" \
    -H "Authorization: Bearer ${token}" \
    -H "Content-Type: application/json" \
    -d "$(python3 -c "import json; print(json.dumps({'warehouse_id': '${WAREHOUSE_ID}', 'statement': '''${statement}''', 'wait_timeout': '30s'}))")" \
  )

  local status
  status=$(echo "$response" | python3 -c "import sys,json; r=json.load(sys.stdin); print(r.get('status',{}).get('state','UNKNOWN'))" 2>/dev/null || echo "ERROR")

  if [ "$status" = "SUCCEEDED" ]; then
    echo "  ✓ OK"
  elif [ "$status" = "CLOSED" ]; then
    echo "  ✓ OK (closed)"
  else
    local error
    error=$(echo "$response" | python3 -c "import sys,json; r=json.load(sys.stdin); print(r.get('status',{}).get('error',{}).get('message','unknown error'))" 2>/dev/null || echo "unknown")
    echo "  ✗ FAILED: $status — $error"
  fi
}

echo "=== Business Definition Editor — Demo Setup ==="
echo "Host: $HOST"
echo "Warehouse: $WAREHOUSE_ID"
echo ""

# Get token
echo "Getting admin token..."
TOKEN=$(get_token)
if [ -z "$TOKEN" ]; then
  echo "ERROR: Could not get token. Run: databricks configure --profile $PROFILE"
  exit 1
fi
echo "  ✓ Token obtained"
echo ""

# Read SQL file and split on semicolons, execute each statement
echo "Executing setup_demo.sql..."
echo ""

# Use python to properly split SQL statements (handles comments and strings)
python3 -c "
import sys, re

with open('${SQL_FILE}', 'r') as f:
    content = f.read()

# Remove single-line comments
lines = []
for line in content.split('\n'):
    stripped = line.strip()
    if stripped.startswith('--'):
        continue
    lines.append(line)

content = '\n'.join(lines)

# Split on semicolons (simple split, good enough for this setup script)
statements = [s.strip() for s in content.split(';') if s.strip()]

for i, stmt in enumerate(statements, 1):
    # Print first line as description
    first_line = stmt.strip().split('\n')[0][:80]
    print(f'STMT:{i}:{first_line}')
    print(f'SQL:{stmt}')
" | while IFS= read -r line; do
  if [[ "$line" == STMT:* ]]; then
    echo "[$( echo "$line" | cut -d: -f2)] $(echo "$line" | cut -d: -f3-)"
  elif [[ "$line" == SQL:* ]]; then
    sql="${line#SQL:}"
    # Accumulate multiline SQL
    current_sql="$sql"
  else
    current_sql="${current_sql}
${line}"
  fi
done

# Simpler approach: just use databricks CLI to run the whole file
echo ""
echo "--- Running via databricks CLI ---"
echo ""

# Split and execute statements one by one
python3 << 'PYEOF'
import subprocess, json, sys, time

HOST = "https://fe-vm-psk-aws-usw2.cloud.databricks.com"
WAREHOUSE_ID = "579ef671f61f0c47"

# Get token
result = subprocess.run(
    ["databricks", "auth", "token", "--profile", "fe-vm-psk-aws-usw2"],
    capture_output=True, text=True, timeout=10,
)
token = json.loads(result.stdout)["access_token"]

# Read SQL file
with open(sys.argv[1] if len(sys.argv) > 1 else "setup_demo.sql", "r") as f:
    content = f.read()

# Remove comment-only lines
lines = [l for l in content.split("\n") if not l.strip().startswith("--")]
content = "\n".join(lines)

# Split on semicolons
statements = [s.strip() for s in content.split(";") if s.strip()]

print(f"Found {len(statements)} SQL statements to execute.\n")

import urllib.request

success = 0
failed = 0
for i, stmt in enumerate(statements, 1):
    first_line = stmt.strip().split("\n")[0][:80]
    print(f"[{i}/{len(statements)}] {first_line}")

    payload = json.dumps({
        "warehouse_id": WAREHOUSE_ID,
        "statement": stmt,
        "wait_timeout": "30s",
    }).encode()

    req = urllib.request.Request(
        f"{HOST}/api/2.0/sql/statements",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )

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

    time.sleep(0.2)  # small delay to avoid rate limiting

print(f"\nDone: {success} succeeded, {failed} failed out of {len(statements)} statements.")
PYEOF

echo ""
echo "=== Setup complete ==="
