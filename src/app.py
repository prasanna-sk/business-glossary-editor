import os
import re
import copy
import json
import time
import uuid
import subprocess
import streamlit as st
import requests
from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config

# ============================================================
# Business Definition Editor
# Manage Unity Catalog table/column descriptions and tags.
# Persona-based access — each persona sees only what their
# service principal token grants access to.
# ============================================================

st.set_page_config(
    page_title="Business Glossary Editor",
    page_icon=":material/edit_note:",
    layout="wide",
)

# --- Configuration ---
_host = os.getenv("DATABRICKS_HOST", "").rstrip("/")
WORKSPACE_HOST = _host if _host.startswith("https://") else f"https://{_host}"
WAREHOUSE_ID = os.getenv("DATABRICKS_WAREHOUSE_ID", "")
GOV_TAG_PREFIX = "gov_"
TAG_KEY_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# --- Persona Configuration ---
# Reuses existing SPs from Genie Access Demo
PERSONAS = {
    "Data Steward (HR)": {
        "token_env": "HR_TOKEN",
        "token_fallback": "",
        "app_id": "",
        "icon": ":material/badge:",
        "color": "#1E88E5",
        "group": "demo_hr_managers",
        "domain": "Human Resources",
        "owning_domain_tag": "human_resources",
    },
    "Data Steward (Finance)": {
        "token_env": "FINANCE_TOKEN",
        "token_fallback": "",
        "app_id": "",
        "icon": ":material/account_balance:",
        "color": "#43A047",
        "group": "demo_finance_analysts",
        "domain": "Finance",
        "owning_domain_tag": "finance",
    },
    "Data Steward (Operations)": {
        "token_env": "OPS_TOKEN",
        "token_fallback": "",
        "app_id": "",
        "icon": ":material/precision_manufacturing:",
        "color": "#E53935",
        "group": "demo_ops_leads",
        "domain": "Operations",
        "owning_domain_tag": "operations",
    },
}


# ============================================================
# Token Management
# ============================================================

def refresh_token(persona_info: dict) -> str:
    """Auto-refresh an expired PAT using admin credentials (OBO flow)."""
    try:
        admin_token_raw = subprocess.run(
            ["databricks", "auth", "token"],
            capture_output=True, text=True, timeout=10,
        )
        admin_token = json.loads(admin_token_raw.stdout).get("access_token", "")
        if not admin_token:
            return ""
        resp = requests.post(
            f"{WORKSPACE_HOST}/api/2.0/token-management/on-behalf-of/tokens",
            headers={"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"},
            json={
                "application_id": persona_info["app_id"],
                "comment": "Auto-refreshed by Business Definition Editor",
                "lifetime_seconds": 7776000,
            },
            timeout=15,
        )
        if resp.status_code == 200:
            new_token = resp.json().get("token_value", "")
            if new_token:
                persona_info["token_fallback"] = new_token
                return new_token
    except Exception:
        pass
    return ""


def get_token(persona_info: dict) -> str:
    return os.getenv(persona_info["token_env"], persona_info["token_fallback"])


def get_workspace_client(persona_name: str) -> WorkspaceClient:
    persona_info = PERSONAS[persona_name]
    token = get_token(persona_info)
    # Clear OAuth env vars injected by Databricks App runtime to prevent
    # conflict with PAT auth used by persona service principals
    for key in ("DATABRICKS_CLIENT_ID", "DATABRICKS_CLIENT_SECRET"):
        os.environ.pop(key, None)
    return WorkspaceClient(config=Config(
        host=WORKSPACE_HOST, token=token, auth_type="pat",
    ))


# ============================================================
# Metadata Functions (SDK)
# ============================================================

def _try_with_refresh(persona_name: str, fn):
    """Execute fn(workspace_client). On auth error, refresh token and retry once."""
    w = get_workspace_client(persona_name)
    try:
        return fn(w)
    except Exception as e:
        err_str = str(e).lower()
        if "unauthorized" in err_str or "forbidden" in err_str or "401" in err_str or "403" in err_str:
            new_token = refresh_token(PERSONAS[persona_name])
            if new_token:
                w = get_workspace_client(persona_name)
                return fn(w)
        raise


DOMAIN_TAG_KEY = "owning_domain"


def _run_sql(w, statement: str) -> list[list]:
    """Execute SQL via statement execution API and return data rows."""
    r = w.statement_execution.execute_statement(
        warehouse_id=WAREHOUSE_ID,
        statement=statement,
        wait_timeout="30s",
    )
    if r.status and r.status.state and r.status.state.value == "SUCCEEDED":
        return r.result.data_array if r.result and r.result.data_array else []
    return []


def _list_tag_assignments(w, entity_type: str, entity_name: str) -> dict:
    """Fetch tags via UC entity_tag_assignments API. Returns {tag_key: tag_value}."""
    tags = list(w.entity_tag_assignments.list(entity_type=entity_type, entity_name=entity_name))
    return {t.tag_key: (t.tag_value or "") for t in tags}


def _discover_cached_domains() -> dict[str, list[dict]]:
    """
    Discover ALL domain-tagged tables in one query using admin token.
    Returns {domain_value: [{catalog, schema, table, full_name}, ...]}.
    Single SQL query — fetched once at startup, shared across all personas.
    Uses the first available persona token (all SPs can see table_tags).
    """
    first_persona = list(PERSONAS.keys())[0]
    def _discover(w):
        rows = _run_sql(w, f"""
            SELECT t.table_catalog, t.table_schema, t.table_name, tt.tag_value
            FROM system.information_schema.tables t
            JOIN system.information_schema.table_tags tt
              ON t.table_catalog = tt.catalog_name
             AND t.table_schema = tt.schema_name
             AND t.table_name = tt.table_name
            WHERE tt.tag_name = '{_esc(DOMAIN_TAG_KEY)}'
            ORDER BY tt.tag_value, t.table_catalog, t.table_schema, t.table_name
        """)
        result: dict[str, list[dict]] = {}
        for r in rows:
            domain_val = r[3]
            result.setdefault(domain_val, []).append({
                "catalog": r[0], "schema": r[1], "table": r[2],
                "full_name": f"{r[0]}.{r[1]}.{r[2]}",
            })
        return result
    return _try_with_refresh(first_persona, _discover)


def _get_persona_tables_for_persona(persona_name: str) -> list[dict]:
    """Get tables for a specific persona from the cached all-domains lookup."""
    all_domains = st.session_state.get("_cached_domains")
    if all_domains is None:
        all_domains = _discover_cached_domains()
        st.session_state["_cached_domains"] = all_domains
    domain_val = PERSONAS[persona_name]["owning_domain_tag"]
    return all_domains.get(domain_val, [])


def list_catalogs(persona_name: str) -> list[str]:
    domain_tables = st.session_state.get("_persona_tables", [])
    return sorted(set(t["catalog"] for t in domain_tables))


def list_schemas(persona_name: str, catalog: str) -> list[str]:
    domain_tables = st.session_state.get("_persona_tables", [])
    return sorted(set(t["schema"] for t in domain_tables if t["catalog"] == catalog))


def list_tables(persona_name: str, catalog: str, schema: str) -> list[str]:
    domain_tables = st.session_state.get("_persona_tables", [])
    return sorted(set(t["table"] for t in domain_tables if t["catalog"] == catalog and t["schema"] == schema))


def _fetch_all_column_tags_bulk(w, catalog: str, schema: str, table: str) -> dict[str, dict]:
    """Fetch all column tags in one SQL query. Returns {col_name: {tag_key: tag_value}}."""
    rows = _run_sql(w, f"""
        SELECT column_name, tag_name, tag_value
        FROM {catalog}.information_schema.column_tags
        WHERE schema_name = '{_esc(schema)}' AND table_name = '{_esc(table)}'
    """)
    result: dict[str, dict] = {}
    for row in rows:
        result.setdefault(row[0], {})[row[1]] = row[2] or ""
    return result


def load_table_metadata(persona_name: str, full_name: str) -> dict:
    """Load table metadata: SDK for table info, SDK for table tags, bulk SQL for column tags."""
    def _load(w):
        t = w.tables.get(full_name=full_name)
        parts = full_name.split(".")
        catalog, schema, table = parts[0], parts[1], parts[2]

        # Table-level tags via UC SDK (single API call)
        table_tags = _list_tag_assignments(w, "tables", full_name)

        # Column-level tags in bulk via information_schema (single SQL call)
        col_tags_bulk = _fetch_all_column_tags_bulk(w, catalog, schema, table)

        columns = []
        if t.columns:
            for col in t.columns:
                columns.append({
                    "name": col.name,
                    "type_name": col.type_text or (col.type_name.value if col.type_name else "UNKNOWN"),
                    "comment": col.comment or "",
                    "tags": col_tags_bulk.get(col.name, {}),
                })

        return {
            "full_name": full_name,
            "comment": t.comment or "",
            "tags": table_tags,
            "columns": columns,
            "owner": t.owner or "",
            "table_type": t.table_type.value if t.table_type else "",
            "data_source_format": t.data_source_format.value if t.data_source_format else "",
            "created_by": t.created_by or "",
            "updated_by": t.updated_by or "",
            "created_at": t.created_at,
            "updated_at": t.updated_at,
        }
    return _try_with_refresh(persona_name, _load)


# ============================================================
# Tag Helpers
# ============================================================

def is_governed_tag(key: str) -> bool:
    return key.startswith(GOV_TAG_PREFIX)


def split_tags(tags: dict) -> tuple[dict, dict]:
    gov = {k: v for k, v in tags.items() if is_governed_tag(k)}
    user = {k: v for k, v in tags.items() if not is_governed_tag(k)}
    return gov, user


def validate_tag_key(key: str) -> str | None:
    """Returns error message or None if valid."""
    if not key:
        return "Tag key cannot be empty"
    if key.startswith(GOV_TAG_PREFIX):
        return f"Cannot add governed tags (prefix '{GOV_TAG_PREFIX}')"
    if not TAG_KEY_PATTERN.match(key):
        return "Tag key must match [a-zA-Z_][a-zA-Z0-9_]*"
    return None


# ============================================================
# SQL Generation
# ============================================================

def _esc(s: str) -> str:
    """Escape single quotes for SQL string literals."""
    return s.replace("\\", "\\\\").replace("'", "\\'")


def gen_table_comment_sql(full_name: str, description: str) -> str:
    return f"COMMENT ON TABLE {full_name} IS '{_esc(description)}'"


def gen_column_comment_sql(full_name: str, col: str, description: str) -> str:
    return f"ALTER TABLE {full_name} ALTER COLUMN `{col}` COMMENT '{_esc(description)}'"


def gen_set_table_tags_sql(full_name: str, tags: dict) -> str:
    pairs = ", ".join(f"'{_esc(k)}' = '{_esc(v)}'" for k, v in tags.items())
    return f"ALTER TABLE {full_name} SET TAGS ({pairs})"


def gen_unset_table_tags_sql(full_name: str, keys: list) -> str:
    ks = ", ".join(f"'{_esc(k)}'" for k in keys)
    return f"ALTER TABLE {full_name} UNSET TAGS ({ks})"


def gen_set_column_tags_sql(full_name: str, col: str, tags: dict) -> str:
    pairs = ", ".join(f"'{_esc(k)}' = '{_esc(v)}'" for k, v in tags.items())
    return f"ALTER TABLE {full_name} ALTER COLUMN `{col}` SET TAGS ({pairs})"


def gen_unset_column_tags_sql(full_name: str, col: str, keys: list) -> str:
    ks = ", ".join(f"'{_esc(k)}'" for k in keys)
    return f"ALTER TABLE {full_name} ALTER COLUMN `{col}` UNSET TAGS ({ks})"


# ============================================================
# SQL Execution
# ============================================================

def execute_sql(persona_name: str, statement: str) -> dict:
    def _exec(w):
        result = w.statement_execution.execute_statement(
            warehouse_id=WAREHOUSE_ID,
            statement=statement,
            wait_timeout="30s",
        )
        state = result.status.state.value if result.status and result.status.state else "UNKNOWN"
        error = None
        if result.status and result.status.error:
            error = result.status.error.message
        return {"status": state, "error": error, "statement": statement}
    return _try_with_refresh(persona_name, _exec)


AUDIT_TABLE = "psk.business_glossary_audit.change_log"


def _log_audit_entries(persona_name: str, entries: list[dict]):
    """Write audit entries to the Delta audit table in a single INSERT."""
    if not entries:
        return
    rows = []
    for e in entries:
        rows.append(
            f"('{e['change_id']}', current_timestamp(), '{_esc(e['persona'])}', "
            f"'{_esc(e['user_group'])}', '{_esc(e['table_full_name'])}', "
            f"'{_esc(e['change_type'])}', '{_esc(e['target'])}', "
            f"'{_esc(e['field'])}', '{_esc(e['old_value'])}', "
            f"'{_esc(e['new_value'])}', '{_esc(e['sql_statement'])}', "
            f"'{_esc(e['status'])}')"
        )
    sql = f"INSERT INTO {AUDIT_TABLE} VALUES\n  " + ",\n  ".join(rows)
    try:
        execute_sql(persona_name, sql)
    except Exception:
        pass  # don't fail the main operation if audit logging fails


def _make_audit_entry(persona_name: str, full_name: str, change_type: str,
                      target: str, field: str, old_val: str, new_val: str,
                      sql_stmt: str, status: str) -> dict:
    return {
        "change_id": str(uuid.uuid4()),
        "persona": persona_name,
        "user_group": PERSONAS[persona_name]["group"],
        "table_full_name": full_name,
        "change_type": change_type,
        "target": target,
        "field": field,
        "old_value": old_val,
        "new_value": new_val,
        "sql_statement": sql_stmt,
        "status": status,
    }


def apply_all_changes(persona_name: str, full_name: str, edits: dict) -> list[dict]:
    """Generate and execute all SQL from the edits dict, with audit logging."""
    original = st.session_state.get("original_metadata", {})
    results = []
    audit_entries = []

    # Table description
    if edits.get("table_description") is not None:
        sql = gen_table_comment_sql(full_name, edits["table_description"])
        r = execute_sql(persona_name, sql)
        results.append(r)
        audit_entries.append(_make_audit_entry(
            persona_name, full_name, "table_description", "(table)", "description",
            original.get("comment", ""), edits["table_description"], sql, r["status"],
        ))

    # Table tags
    tt = edits.get("table_tags", {})
    combined_set = {**tt.get("added", {}), **tt.get("modified", {})}
    if combined_set:
        sql = gen_set_table_tags_sql(full_name, combined_set)
        r = execute_sql(persona_name, sql)
        results.append(r)
        for k, v in combined_set.items():
            old_v = original.get("tags", {}).get(k, "")
            ct = "table_tag_set"
            audit_entries.append(_make_audit_entry(
                persona_name, full_name, ct, "(table)", k, old_v, v, sql, r["status"],
            ))
    if tt.get("removed"):
        sql = gen_unset_table_tags_sql(full_name, tt["removed"])
        r = execute_sql(persona_name, sql)
        results.append(r)
        for k in tt["removed"]:
            old_v = original.get("tags", {}).get(k, "")
            audit_entries.append(_make_audit_entry(
                persona_name, full_name, "table_tag_unset", "(table)", k, old_v, "", sql, r["status"],
            ))

    # Column changes
    for col_name, col_edits in edits.get("columns", {}).items():
        orig_col = next((c for c in original.get("columns", []) if c["name"] == col_name), {})
        if col_edits.get("description") is not None:
            sql = gen_column_comment_sql(full_name, col_name, col_edits["description"])
            r = execute_sql(persona_name, sql)
            results.append(r)
            audit_entries.append(_make_audit_entry(
                persona_name, full_name, "column_description", col_name, "description",
                orig_col.get("comment", ""), col_edits["description"], sql, r["status"],
            ))
        ct = col_edits.get("tags", {})
        col_set = {**ct.get("added", {}), **ct.get("modified", {})}
        if col_set:
            sql = gen_set_column_tags_sql(full_name, col_name, col_set)
            r = execute_sql(persona_name, sql)
            results.append(r)
            for k, v in col_set.items():
                old_v = orig_col.get("tags", {}).get(k, "")
                audit_entries.append(_make_audit_entry(
                    persona_name, full_name, "column_tag_set", col_name, k, old_v, v, sql, r["status"],
                ))
        if ct.get("removed"):
            sql = gen_unset_column_tags_sql(full_name, col_name, ct["removed"])
            r = execute_sql(persona_name, sql)
            results.append(r)
            for k in ct["removed"]:
                old_v = orig_col.get("tags", {}).get(k, "")
                audit_entries.append(_make_audit_entry(
                    persona_name, full_name, "column_tag_unset", col_name, k, old_v, "", sql, r["status"],
                ))

    # Write audit log
    _log_audit_entries(persona_name, audit_entries)

    return results


def fetch_audit_log(persona_name: str, limit: int = 50) -> list[list]:
    """Fetch recent audit log entries."""
    def _fetch(w):
        return _run_sql(w, f"""
            SELECT timestamp, persona, table_full_name, change_type,
                   target, field, old_value, new_value, status
            FROM {AUDIT_TABLE}
            ORDER BY timestamp DESC
            LIMIT {limit}
        """)
    return _try_with_refresh(persona_name, _fetch)


# ============================================================
# Change Tracking
# ============================================================

def compute_edits() -> dict:
    """Compare current session state against original_metadata to build edits dict."""
    original = st.session_state.get("original_metadata")
    if not original:
        return {}

    edits = {
        "table_description": None,
        "table_tags": {"added": {}, "removed": [], "modified": {}},
        "columns": {},
    }

    # Table description
    current_desc = st.session_state.get("edit_table_desc", "")
    if current_desc != original.get("comment", ""):
        edits["table_description"] = current_desc

    # Table user tags
    orig_gov, orig_user = split_tags(original.get("tags", {}))
    current_user_tags = st.session_state.get("edit_table_user_tags", [])

    # Build current tag dict from the list
    current_tag_dict = {}
    for tag_entry in current_user_tags:
        k, v = tag_entry.get("key", ""), tag_entry.get("value", "")
        if k:
            current_tag_dict[k] = v

    # Detect added, modified, removed
    for k, v in current_tag_dict.items():
        if k not in orig_user:
            edits["table_tags"]["added"][k] = v
        elif orig_user[k] != v:
            edits["table_tags"]["modified"][k] = v
    for k in orig_user:
        if k not in current_tag_dict:
            edits["table_tags"]["removed"].append(k)

    # Column changes
    for col in original.get("columns", []):
        col_name = col["name"]
        col_edits = {"description": None, "tags": {"added": {}, "removed": [], "modified": {}}}

        # Description
        current_col_desc = st.session_state.get(f"edit_col_desc_{col_name}", "")
        if current_col_desc != col.get("comment", ""):
            col_edits["description"] = current_col_desc

        # User tags
        _, orig_col_user = split_tags(col.get("tags", {}))
        current_col_tags = st.session_state.get(f"edit_col_tags_{col_name}", [])
        current_col_dict = {}
        for tag_entry in current_col_tags:
            k, v = tag_entry.get("key", ""), tag_entry.get("value", "")
            if k:
                current_col_dict[k] = v

        for k, v in current_col_dict.items():
            if k not in orig_col_user:
                col_edits["tags"]["added"][k] = v
            elif orig_col_user[k] != v:
                col_edits["tags"]["modified"][k] = v
        for k in orig_col_user:
            if k not in current_col_dict:
                col_edits["tags"]["removed"].append(k)

        # Only include column if there are actual changes
        has_desc = col_edits["description"] is not None
        has_tags = col_edits["tags"]["added"] or col_edits["tags"]["removed"] or col_edits["tags"]["modified"]
        if has_desc or has_tags:
            edits["columns"][col_name] = col_edits

    return edits


def count_changes(edits: dict) -> int:
    count = 0
    if edits.get("table_description") is not None:
        count += 1
    tt = edits.get("table_tags", {})
    count += len(tt.get("added", {})) + len(tt.get("removed", [])) + len(tt.get("modified", {}))
    for col_edits in edits.get("columns", {}).values():
        if col_edits.get("description") is not None:
            count += 1
        ct = col_edits.get("tags", {})
        count += len(ct.get("added", {})) + len(ct.get("removed", [])) + len(ct.get("modified", {}))
    return count


def has_any_real_edits(edits: dict) -> bool:
    """Check if there are any real changes beyond empty dicts."""
    if edits.get("table_description") is not None:
        return True
    tt = edits.get("table_tags", {})
    if tt.get("added") or tt.get("removed") or tt.get("modified"):
        return True
    for col_edits in edits.get("columns", {}).values():
        if col_edits.get("description") is not None:
            return True
        ct = col_edits.get("tags", {})
        if ct.get("added") or ct.get("removed") or ct.get("modified"):
            return True
    return False


# ============================================================
# Custom CSS
# ============================================================

st.markdown("""
<style>
    .modified-indicator {
        display: inline-block;
        background: #FFF3E0;
        color: #E65100;
        font-size: 0.75rem;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 10px;
        border: 1px solid #FFB74D;
        margin-left: 8px;
        vertical-align: middle;
    }
    .gov-tag {
        display: inline-flex;
        align-items: center;
        font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', 'Consolas', monospace;
        font-size: 0.8rem;
        padding: 5px 10px;
        border-radius: 6px;
        margin: 3px 4px 3px 0;
        border: 1px solid;
    }
    .gov-tag .lock { margin-right: 6px; font-size: 0.7rem; }
    .gov-tag .tag-key { font-weight: 600; }
    .gov-tag .tag-val { font-weight: 400; margin-left: 2px; }
    .gov-tag-classification {
        background: #FCE4EC; color: #880E4F; border-color: #F48FB1;
    }
    .gov-tag-retention {
        background: #E8EAF6; color: #283593; border-color: #9FA8DA;
    }
    .gov-tag-compliance {
        background: #FFF3E0; color: #E65100; border-color: #FFB74D;
    }
    .gov-tag-sensitivity {
        background: #FBE9E7; color: #BF360C; border-color: #FFAB91;
    }
    .gov-tag-pii {
        background: #F3E5F5; color: #6A1B9A; border-color: #CE93D8;
    }
    .gov-tag-default {
        background: #ECEFF1; color: #37474F; border-color: #B0BEC5;
    }
    .user-tag {
        display: inline-flex;
        align-items: center;
        font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', 'Consolas', monospace;
        font-size: 0.8rem;
        padding: 5px 10px;
        border-radius: 6px;
        margin: 3px 4px 3px 0;
        background: #E8F5E9;
        color: #1B5E20;
        border: 1px solid #A5D6A7;
    }
    .user-tag .tag-key { font-weight: 600; }
    .user-tag .tag-val { font-weight: 400; margin-left: 2px; }
    .change-count-badge {
        background: #FF9800;
        color: white;
        font-weight: 700;
        padding: 2px 10px;
        border-radius: 12px;
        font-size: 0.9rem;
    }
    .diff-added { color: #2E7D32; font-weight: 600; }
    .diff-removed { color: #C62828; font-weight: 600; }
    .diff-modified { color: #E65100; font-weight: 600; }
    .table-info-grid {
        display: grid;
        grid-template-columns: 1fr 1fr 1fr;
        gap: 12px;
        margin-bottom: 16px;
    }
    .table-info-item {
        background: #FAFAFA;
        border: 1px solid #E0E0E0;
        border-radius: 8px;
        padding: 10px 14px;
    }
    .table-info-item .label {
        font-size: 0.72rem;
        color: #757575;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        margin-bottom: 2px;
    }
    .table-info-item .value {
        font-size: 0.9rem;
        font-weight: 600;
        color: #212121;
        font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace;
    }
    .cert-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 14px;
        border-radius: 8px;
        font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace;
        font-size: 0.85rem;
        font-weight: 600;
    }
    .cert-badge.certified {
        background: #E8F5E9;
        color: #1B5E20;
        border: 1.5px solid #66BB6A;
    }
    .cert-badge.not-certified {
        background: #FAFAFA;
        color: #9E9E9E;
        border: 1px solid #E0E0E0;
    }
    .cert-detail {
        font-size: 0.78rem;
        color: #616161;
        font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace;
        margin-top: 4px;
    }
</style>
""", unsafe_allow_html=True)


# ============================================================
# Confirmation Dialog
# ============================================================

@st.dialog("Confirm Changes", width="large")
def confirm_submit_dialog(edits: dict, full_name: str, persona_name: str):
    st.markdown("### Review changes before applying")
    st.markdown(f"**Table**: `{full_name}`")
    st.divider()
    _render_diff(edits)
    st.divider()

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Cancel", use_container_width=True):
            st.rerun()
    with col2:
        if st.button("Apply Changes", type="primary", use_container_width=True):
            with st.spinner("Applying changes..."):
                results = apply_all_changes(persona_name, full_name, edits)
            all_ok = all(r["status"] == "SUCCEEDED" for r in results)
            if all_ok:
                st.success(f"All {len(results)} statement(s) executed successfully!")
            else:
                for r in results:
                    if r["status"] == "SUCCEEDED":
                        st.success(f"`{r['statement'][:80]}...`")
                    else:
                        st.error(f"`{r['statement'][:80]}...` — {r['error']}")
            # Clear edit state and reload metadata fresh
            for k in [k for k in list(st.session_state.keys()) if k.startswith(("edit_", "widget_"))]:
                del st.session_state[k]
            try:
                new_meta = load_table_metadata(persona_name, full_name)
                st.session_state["table_metadata"] = new_meta
                st.session_state["original_metadata"] = copy.deepcopy(new_meta)
                _init_edit_state_from_metadata(new_meta)
            except Exception:
                pass
            st.toast("Changes applied! Metadata reloaded." if all_ok else "Some changes failed.")
            time.sleep(1)
            st.rerun()


# ============================================================
# Diff Rendering
# ============================================================

def _render_diff(edits: dict):
    original = st.session_state.get("original_metadata", {})

    if edits.get("table_description") is not None:
        st.markdown("**Table Description**")
        st.markdown(f'<span class="diff-removed">- {original.get("comment", "(empty)")}</span>', unsafe_allow_html=True)
        st.markdown(f'<span class="diff-added">+ {edits["table_description"]}</span>', unsafe_allow_html=True)
        st.markdown("")

    tt = edits.get("table_tags", {})
    if tt.get("added") or tt.get("removed") or tt.get("modified"):
        st.markdown("**Table Tags**")
        for k, v in tt.get("added", {}).items():
            st.markdown(f'<span class="diff-added">+ Added: `{k}` = `{v}`</span>', unsafe_allow_html=True)
        for k in tt.get("removed", []):
            orig_val = original.get("tags", {}).get(k, "")
            st.markdown(f'<span class="diff-removed">- Removed: `{k}` (was `{orig_val}`)</span>', unsafe_allow_html=True)
        for k, v in tt.get("modified", {}).items():
            orig_val = original.get("tags", {}).get(k, "")
            st.markdown(f'<span class="diff-modified">~ Modified: `{k}`: `{orig_val}` → `{v}`</span>', unsafe_allow_html=True)
        st.markdown("")

    for col_name, col_edits in edits.get("columns", {}).items():
        orig_col = next((c for c in original.get("columns", []) if c["name"] == col_name), {})
        st.markdown(f"**Column: `{col_name}`**")

        if col_edits.get("description") is not None:
            st.markdown(f'<span class="diff-removed">- {orig_col.get("comment", "(empty)")}</span>', unsafe_allow_html=True)
            st.markdown(f'<span class="diff-added">+ {col_edits["description"]}</span>', unsafe_allow_html=True)

        ct = col_edits.get("tags", {})
        for k, v in ct.get("added", {}).items():
            st.markdown(f'<span class="diff-added">  + Added: `{k}` = `{v}`</span>', unsafe_allow_html=True)
        for k in ct.get("removed", []):
            orig_val = orig_col.get("tags", {}).get(k, "")
            st.markdown(f'<span class="diff-removed">  - Removed: `{k}` (was `{orig_val}`)</span>', unsafe_allow_html=True)
        for k, v in ct.get("modified", {}).items():
            orig_val = orig_col.get("tags", {}).get(k, "")
            st.markdown(f'<span class="diff-modified">  ~ Modified: `{k}`: `{orig_val}` → `{v}`</span>', unsafe_allow_html=True)
        st.markdown("")


# ============================================================
# Edit State Initialization
# ============================================================

def _init_edit_state_from_metadata(meta: dict):
    """Initialize all editable session state from loaded metadata."""
    st.session_state["edit_table_desc"] = meta.get("comment", "")

    _, user_tags = split_tags(meta.get("tags", {}))
    st.session_state["edit_table_user_tags"] = [
        {"key": k, "value": v} for k, v in sorted(user_tags.items())
    ]

    for col in meta.get("columns", []):
        col_name = col["name"]
        st.session_state[f"edit_col_desc_{col_name}"] = col.get("comment", "")
        _, col_user_tags = split_tags(col.get("tags", {}))
        st.session_state[f"edit_col_tags_{col_name}"] = [
            {"key": k, "value": v} for k, v in sorted(col_user_tags.items())
        ]


# ============================================================
# UI — Tag Editor Component
# ============================================================

def _gov_tag_color_class(key: str) -> str:
    """Map governed tag key to a color class."""
    k = key.lower()
    if "classification" in k:
        return "gov-tag-classification"
    if "retention" in k:
        return "gov-tag-retention"
    if "compliance" in k:
        return "gov-tag-compliance"
    if "sensitivity" in k:
        return "gov-tag-sensitivity"
    if "pii" in k:
        return "gov-tag-pii"
    return "gov-tag-default"


def render_governed_tags(tags: dict):
    """Render governed tags as color-coded read-only badges."""
    if not tags:
        st.caption("No governed tags")
        return
    html = ""
    for k, v in sorted(tags.items()):
        css_class = _gov_tag_color_class(k)
        html += f'<span class="gov-tag {css_class}"><span class="lock">🔒</span><span class="tag-key">{k}</span><span class="tag-val">: {v}</span></span>'
    st.markdown(html, unsafe_allow_html=True)


def render_user_tag_editor(tag_list_key: str, label_prefix: str = ""):
    """Render editable user tags."""
    # Include loaded table name in widget keys to avoid cross-table collisions
    table_id = st.session_state.get("_loaded_table", "")
    wk_prefix = f"{tag_list_key}_{table_id}"

    tags = st.session_state.get(tag_list_key, [])

    indices_to_remove = []
    for i, tag_entry in enumerate(tags):
        c1, c2, c3 = st.columns([2, 3, 0.5])
        with c1:
            new_key = st.text_input(
                "Key", value=tag_entry["key"],
                key=f"{wk_prefix}_k_{i}",
                label_visibility="collapsed",
                placeholder="tag_key",
            )
        with c2:
            new_val = st.text_input(
                "Value", value=tag_entry["value"],
                key=f"{wk_prefix}_v_{i}",
                label_visibility="collapsed",
                placeholder="tag_value",
            )
        with c3:
            if st.button("✕", key=f"{wk_prefix}_del_{i}", help="Remove tag"):
                indices_to_remove.append(i)

        if new_key and new_key != tag_entry["key"]:
            err = validate_tag_key(new_key)
            if err:
                st.warning(err, icon="⚠️")

        tags[i] = {"key": new_key, "value": new_val}

    for i in sorted(indices_to_remove, reverse=True):
        tags.pop(i)

    if st.button("+ Add Tag", key=f"{wk_prefix}_add"):
        tags.append({"key": "", "value": ""})

    st.session_state[tag_list_key] = tags


# ============================================================
# UI — Sidebar
# ============================================================

with st.sidebar:
    st.markdown("### Business Glossary Editor")

    # Persona selector
    persona_name = st.selectbox(
        "Persona",
        options=list(PERSONAS.keys()),
        key="persona_select",
        help="Switch persona to see different Unity Catalog scopes",
    )

    # Detect persona change — clear per-persona state, keep shared cache
    if st.session_state.get("_active_persona") != persona_name:
        st.session_state["_active_persona"] = persona_name
        keys_to_clear = [k for k in list(st.session_state.keys())
                         if k.startswith(("_persona_tables", "_loaded_table",
                                          "edit_", "widget_", "table_metadata",
                                          "original_metadata"))]
        for key in keys_to_clear:
            st.session_state.pop(key, None)
        # _cached_domains is intentionally preserved — shared across personas

    persona_info = PERSONAS[persona_name]
    st.info(f"**{persona_info['domain']}** domain\nGroup: `{persona_info['group']}`")

    st.divider()

    # Discover domain tables (one query at startup, cached for all personas)
    try:
        if "_cached_domains" not in st.session_state:
            with st.spinner("Loading domain tables..."):
                st.session_state["_cached_domains"] = _discover_cached_domains()
        if "_persona_tables" not in st.session_state:
            st.session_state["_persona_tables"] = _get_persona_tables_for_persona(persona_name)
    except Exception as e:
        st.error(f"Error discovering domain tables: {e}")
        st.session_state["_persona_tables"] = []

    domain_tag_val = PERSONAS[persona_name]["owning_domain_tag"]
    st.caption(f"Tables tagged `{DOMAIN_TAG_KEY}` = `{domain_tag_val}`")

    # Catalog selector (derived from cached domain tables)
    catalogs = list_catalogs(persona_name)
    if catalogs:
        selected_catalog = st.selectbox("Catalog", catalogs, key="cat_select")
    else:
        st.warning("No catalogs with tables in your domain")
        selected_catalog = None

    # Schema selector (derived from cached domain tables)
    schemas = list_schemas(persona_name, selected_catalog) if selected_catalog else []
    if schemas:
        selected_schema = st.selectbox("Schema", schemas, key="schema_select")
    else:
        selected_schema = None
        if selected_catalog:
            st.caption("No schemas in this catalog for your domain")

    # Table selector (derived from cached domain tables)
    tables = list_tables(persona_name, selected_catalog, selected_schema) if (selected_catalog and selected_schema) else []
    if tables:
        selected_table = st.selectbox("Table", tables, key="table_select")
    else:
        selected_table = None
        if selected_schema:
            st.caption("No tables in your domain for this schema")

    st.divider()

    # Load metadata for selected table
    full_name = f"{selected_catalog}.{selected_schema}.{selected_table}" if selected_table else None

    # Detect table change or missing metadata (browser refresh)
    _need_load = (
        full_name
        and (
            full_name != st.session_state.get("_loaded_table")
            or "table_metadata" not in st.session_state
            or "original_metadata" not in st.session_state
        )
    )
    if _need_load:
        # Clear ALL edit/widget state from previous table
        keys_to_clear = [k for k in list(st.session_state.keys())
                         if k.startswith(("edit_", "widget_", "_col_page"))]
        for key in keys_to_clear:
            del st.session_state[key]

        with st.spinner("Loading metadata..."):
            try:
                meta = load_table_metadata(persona_name, full_name)
                st.session_state["table_metadata"] = meta
                st.session_state["original_metadata"] = copy.deepcopy(meta)
                st.session_state["_loaded_table"] = full_name
                _init_edit_state_from_metadata(meta)
                # Force rerun so widgets render fresh with new values
                st.rerun()
            except Exception as e:
                st.error(f"Error loading table metadata: {e}")
                st.session_state.pop("table_metadata", None)

    # Actions
    if st.button("Reload Metadata", use_container_width=True, disabled=not full_name):
        st.session_state.pop("_loaded_table", None)
        st.session_state.pop("_persona_tables", None)
        st.session_state.pop("_cached_domains", None)
        st.rerun()

    if st.button("Discard All Changes", use_container_width=True, disabled=not full_name):
        meta = st.session_state.get("original_metadata")
        if meta:
            _init_edit_state_from_metadata(meta)
            st.rerun()

    # Change count badge
    edits = compute_edits()
    n_changes = count_changes(edits)
    if n_changes > 0:
        st.markdown(f'<span class="change-count-badge">{n_changes} pending change{"s" if n_changes != 1 else ""}</span>', unsafe_allow_html=True)


# ============================================================
# UI — Main Area
# ============================================================

if not st.session_state.get("table_metadata"):
    st.markdown("## Business Glossary Editor")
    st.markdown("Select a **catalog → schema → table** from the sidebar to begin editing metadata.")
    st.markdown("""
    **What you can do:**
    - Edit table and column descriptions
    - Add, edit, or remove **user tags**
    - View (but not edit) **governed tags** (prefixed with `gov_`)
    - Review all changes before committing
    """)
    st.stop()

meta = st.session_state["table_metadata"]
full_name = meta["full_name"]
_parts = full_name.split(".")
_catalog_name = _parts[0] if len(_parts) > 0 else ""
_schema_name = _parts[1] if len(_parts) > 1 else ""
_table_name = _parts[2] if len(_parts) > 2 else ""
edits = compute_edits()
n_changes = count_changes(edits)

# Header — human-friendly breakdown
hdr_col1, hdr_col2 = st.columns([4, 1])
with hdr_col1:
    st.markdown(f"## {_table_name}")
    st.markdown(f"""
    <div class="table-info-grid" style="grid-template-columns: 1fr 1fr 1fr; margin-top: -8px;">
        <div class="table-info-item">
            <div class="label">Catalog</div>
            <div class="value">{_catalog_name}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Schema</div>
            <div class="value">{_schema_name}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Table</div>
            <div class="value">{_table_name}</div>
        </div>
    </div>
    """, unsafe_allow_html=True)
with hdr_col2:
    if n_changes > 0:
        st.markdown(f'<div style="text-align:right; padding-top:4px;"><span class="change-count-badge">{n_changes} pending</span></div>', unsafe_allow_html=True)

tab_table, tab_columns, tab_review, tab_audit = st.tabs(["Table Metadata", "Column Metadata", "Review & Submit", "Audit Log"])

# ---- Tab 1: Table Metadata ----
with tab_table:
    # About this table
    st.markdown("### About This Table")
    _ts_created = meta.get("created_at")
    _ts_updated = meta.get("updated_at")
    _created_str = time.strftime("%Y-%m-%d %H:%M", time.gmtime(_ts_created / 1000)) if _ts_created else "—"
    _updated_str = time.strftime("%Y-%m-%d %H:%M", time.gmtime(_ts_updated / 1000)) if _ts_updated else "—"
    st.markdown(f"""
    <div class="table-info-grid">
        <div class="table-info-item">
            <div class="label">Owner</div>
            <div class="value">{meta.get("owner", "—")}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Type</div>
            <div class="value">{meta.get("table_type", "—")}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Data Source</div>
            <div class="value">{meta.get("data_source_format", "—")}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Created By</div>
            <div class="value">{meta.get("created_by", "—")}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Created</div>
            <div class="value">{_created_str}</div>
        </div>
        <div class="table-info-item">
            <div class="label">Last Updated</div>
            <div class="value">{_updated_str}</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # Certification status (derived from tags)
    _all_tags = meta.get("tags", {})
    _is_certified = _all_tags.get("certified", "").lower() == "true"
    _certified_by = _all_tags.get("certified_by", "")
    _cert_date = _all_tags.get("certification_date", "")
    if _is_certified:
        _cert_detail = ""
        if _certified_by:
            _cert_detail += f"By: {_certified_by}"
        if _cert_date:
            _cert_detail += f" &nbsp;|&nbsp; Date: {_cert_date}" if _cert_detail else f"Date: {_cert_date}"
        st.markdown(f"""
        <div style="margin-bottom: 16px;">
            <span class="cert-badge certified">✅ Certified</span>
            {'<div class="cert-detail">' + _cert_detail + '</div>' if _cert_detail else ''}
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown("""
        <div style="margin-bottom: 16px;">
            <span class="cert-badge not-certified">○ Not Certified</span>
        </div>
        """, unsafe_allow_html=True)

    # Description
    st.markdown("### Table Description")
    orig_desc = st.session_state.get("original_metadata", {}).get("comment", "")
    current_desc = st.session_state.get("edit_table_desc", "")
    desc_modified = current_desc != orig_desc

    if desc_modified:
        st.markdown('<span class="modified-indicator">● modified</span>', unsafe_allow_html=True)

    new_desc = st.text_area(
        "Description",
        value=current_desc,
        key=f"widget_table_desc_{_table_name}",
        height=100,
        label_visibility="collapsed",
    )
    if new_desc != st.session_state.get("edit_table_desc"):
        st.session_state["edit_table_desc"] = new_desc
        st.rerun()

    # All tags display (read-only, color-coded)
    st.markdown("### Tags")
    gov_tags, user_tags_current = split_tags(meta.get("tags", {}))
    all_tags_html = ""
    for k, v in sorted(gov_tags.items()):
        css_class = _gov_tag_color_class(k)
        all_tags_html += f'<span class="gov-tag {css_class}"><span class="lock">🔒</span><span class="tag-key">{k}</span><span class="tag-val">: {v}</span></span>'
    # Show current user tags as green badges
    current_user_tags_list = st.session_state.get("edit_table_user_tags", [])
    for tag_entry in current_user_tags_list:
        k, v = tag_entry.get("key", ""), tag_entry.get("value", "")
        if k:
            all_tags_html += f'<span class="user-tag"><span class="tag-key">{k}</span><span class="tag-val">: {v}</span></span>'
    if all_tags_html:
        st.markdown(all_tags_html, unsafe_allow_html=True)
    else:
        st.caption("No tags")

    # Editable user tags section
    st.markdown("### Edit User Tags")
    orig_user_tags = split_tags(st.session_state.get("original_metadata", {}).get("tags", {}))[1]
    current_user_tags = st.session_state.get("edit_table_user_tags", [])
    current_dict = {t["key"]: t["value"] for t in current_user_tags if t["key"]}
    user_tags_modified = current_dict != orig_user_tags

    if user_tags_modified:
        st.markdown('<span class="modified-indicator">● modified</span>', unsafe_allow_html=True)
    render_user_tag_editor("edit_table_user_tags")


# ---- Tab 2: Column Metadata ----
with tab_columns:
    all_columns = meta.get("columns", [])
    total_cols = len(all_columns)
    PAGE_SIZE = 10

    # Pagination
    if total_cols > PAGE_SIZE:
        total_pages = (total_cols + PAGE_SIZE - 1) // PAGE_SIZE
        page = st.number_input(
            f"Page (1–{total_pages})", min_value=1, max_value=total_pages,
            value=st.session_state.get("_col_page", 1), key="widget_col_page",
        )
        st.session_state["_col_page"] = page
        start = (page - 1) * PAGE_SIZE
        page_columns = all_columns[start:start + PAGE_SIZE]
        st.caption(f"Showing columns {start + 1}–{min(start + PAGE_SIZE, total_cols)} of {total_cols}")
    else:
        page_columns = all_columns

    # Column header row
    h1, h2, h3, h4, h5 = st.columns([1.5, 1, 2.5, 2, 2])
    with h1:
        st.markdown("**Column**")
    with h2:
        st.markdown("**Type**")
    with h3:
        st.markdown("**Description**")
    with h4:
        st.markdown("**Governed Tags**")
    with h5:
        st.markdown("**User Tags**")

    st.divider()

    for col in page_columns:
        col_name = col["name"]
        type_name = col["type_name"]
        orig_col_desc = next(
            (c.get("comment", "") for c in st.session_state.get("original_metadata", {}).get("columns", []) if c["name"] == col_name),
            ""
        )
        current_col_desc = st.session_state.get(f"edit_col_desc_{col_name}", "")
        desc_modified = current_col_desc != orig_col_desc

        orig_col_user = split_tags(
            next((c.get("tags", {}) for c in st.session_state.get("original_metadata", {}).get("columns", []) if c["name"] == col_name), {})
        )[1]
        current_col_tags = st.session_state.get(f"edit_col_tags_{col_name}", [])
        current_col_dict = {t["key"]: t["value"] for t in current_col_tags if t["key"]}
        tags_modified = current_col_dict != orig_col_user

        c1, c2, c3, c4, c5 = st.columns([1.5, 1, 2.5, 2, 2])
        with c1:
            if desc_modified or tags_modified:
                st.markdown(f'`{col_name}` <span class="modified-indicator">●</span>', unsafe_allow_html=True)
            else:
                st.markdown(f"`{col_name}`")
        with c2:
            st.caption(type_name)
        with c3:
            new_col_desc = st.text_input(
                "desc", value=current_col_desc,
                key=f"widget_col_desc_{_table_name}_{col_name}",
                label_visibility="collapsed",
                placeholder="Add description...",
            )
            if new_col_desc != st.session_state.get(f"edit_col_desc_{col_name}"):
                st.session_state[f"edit_col_desc_{col_name}"] = new_col_desc
                st.rerun()
        with c4:
            gov_col_tags, _ = split_tags(col.get("tags", {}))
            render_governed_tags(gov_col_tags)
        with c5:
            render_user_tag_editor(f"edit_col_tags_{col_name}", label_prefix=col_name)


# ---- Tab 3: Review & Submit ----
with tab_review:
    st.markdown("### Pending Changes")
    review_edits = compute_edits()
    review_n = count_changes(review_edits)

    if not has_any_real_edits(review_edits):
        st.info("No changes to submit. Edit descriptions or tags in the other tabs.")
    else:
        st.markdown(f"**{review_n}** change(s) ready to apply:")
        st.divider()
        _render_diff(review_edits)
        st.divider()

        if st.button("Submit Changes", type="primary", use_container_width=True, key="review_submit"):
            confirm_submit_dialog(review_edits, full_name, persona_name)

# ---- Tab 4: Audit Log ----
with tab_audit:
    st.markdown("### Change History")
    st.caption(f"All metadata changes recorded in `{AUDIT_TABLE}`")

    # Filter options
    audit_col1, audit_col2 = st.columns([1, 1])
    with audit_col1:
        audit_filter = st.selectbox(
            "Show changes for",
            ["All tables", f"This table ({_table_name})"],
            key="audit_filter",
        )
    with audit_col2:
        audit_limit = st.selectbox("Rows", [25, 50, 100], index=1, key="audit_limit")

    if st.button("Refresh Audit Log", key="audit_refresh"):
        st.session_state.pop("_audit_cache", None)

    # Fetch audit data
    if "_audit_cache" not in st.session_state or st.session_state.get("_audit_filter_prev") != (audit_filter, audit_limit):
        try:
            if "This table" in audit_filter:
                def _fetch_table_audit(w):
                    return _run_sql(w, f"""
                        SELECT timestamp, persona, table_full_name, change_type,
                               target, field, old_value, new_value, status
                        FROM {AUDIT_TABLE}
                        WHERE table_full_name = '{_esc(full_name)}'
                        ORDER BY timestamp DESC
                        LIMIT {audit_limit}
                    """)
                audit_rows = _try_with_refresh(persona_name, _fetch_table_audit)
            else:
                audit_rows = fetch_audit_log(persona_name, limit=audit_limit)
            st.session_state["_audit_cache"] = audit_rows
            st.session_state["_audit_filter_prev"] = (audit_filter, audit_limit)
        except Exception as e:
            st.error(f"Error loading audit log: {e}")
            audit_rows = []
    else:
        audit_rows = st.session_state.get("_audit_cache", [])

    if not audit_rows:
        st.info("No changes recorded yet. Changes will appear here after you submit edits.")
    else:
        cols = ["Timestamp", "Persona", "Table", "Change Type",
                "Target", "Field", "Old Value", "New Value", "Status"]
        # Render as a table
        header_html = "".join(f"<th style='text-align:left; padding:6px 10px; background:#F5F5F5; font-size:0.8rem;'>{c}</th>" for c in cols)
        rows_html = ""
        for row in audit_rows:
            status = row[8] if len(row) > 8 else ""
            status_color = "#1B5E20" if status == "SUCCEEDED" else "#C62828"
            cells = ""
            for j, cell in enumerate(row):
                val = cell or ""
                if j == 8:  # Status column
                    cells += f"<td style='padding:5px 10px; color:{status_color}; font-weight:600; font-size:0.8rem;'>{val}</td>"
                else:
                    cells += f"<td style='padding:5px 10px; font-size:0.8rem; font-family:SF Mono,Consolas,monospace;'>{val}</td>"
            rows_html += f"<tr style='border-bottom:1px solid #EEE;'>{cells}</tr>"

        st.markdown(f"""
        <div style="overflow-x:auto; max-height:400px; overflow-y:auto;">
        <table style="width:100%; border-collapse:collapse;">
            <thead><tr>{header_html}</tr></thead>
            <tbody>{rows_html}</tbody>
        </table>
        </div>
        """, unsafe_allow_html=True)

        st.caption(f"Showing {len(audit_rows)} most recent entries")

# ---- Persistent submit bar (always visible after tabs) ----
final_edits = compute_edits()
final_n = count_changes(final_edits)
if final_n > 0:
    st.divider()
    sub_col1, sub_col2, sub_col3 = st.columns([2, 1, 1])
    with sub_col1:
        st.markdown(f'<span class="change-count-badge">{final_n} pending change{"s" if final_n != 1 else ""}</span>', unsafe_allow_html=True)
    with sub_col2:
        if st.button("Discard", use_container_width=True, key="bottom_discard"):
            orig = st.session_state.get("original_metadata")
            if orig:
                _init_edit_state_from_metadata(orig)
                st.rerun()
    with sub_col3:
        if st.button("Submit Changes", type="primary", use_container_width=True, key="bottom_submit"):
            confirm_submit_dialog(final_edits, full_name, persona_name)
