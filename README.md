# Business Glossary Editor

A Databricks App for Data Stewards to manage Unity Catalog table and column metadata — descriptions and tags — through a visual interface with governance controls.

## What It Does

- **Browse** catalogs, schemas, and tables scoped to the logged-in persona's domain (via `owning_domain` tag)
- **View** table info (owner, type, data source, certification status, created/updated dates)
- **Edit** table and column descriptions
- **Manage tags**: add, edit, or remove **user tags**; view (but not edit) **governed tags** (`gov_*` prefix)
- **Review changes** before committing — diff view with before/after
- **Audit trail** — all changes logged to a Delta table (`business_glossary_audit.change_log`)
- **Persona-based access** — 3 demo personas (HR, Finance, Ops) show different tables based on UC permissions + `owning_domain` tags

## Architecture

```
┌──────────────────────────────┐
│     Streamlit Frontend       │
│  (persona switcher, editor)  │
└──────────┬───────────────────┘
           │
           ▼
┌──────────────────────────────┐
│   Databricks Python SDK      │
│  WorkspaceClient (per-SP)    │
└──────────┬───────────────────┘
           │
    ┌──────┴──────┐
    ▼             ▼
┌────────┐  ┌──────────────┐
│ UC SDK │  │ SQL Warehouse │
│  APIs  │  │  (ALTER/DDL)  │
└────┬───┘  └──────┬───────┘
     │             │
     ▼             ▼
┌──────────────────────────────┐
│     Unity Catalog            │
│  (Delta tables, tags,        │
│   descriptions, audit)       │
└──────────────────────────────┘
```

### How Permissions Work

- **Discovery**: `information_schema.table_tags` query filtered by `owning_domain` tag — scoped to SP's UC permissions
- **Metadata read**: UC SDK `tables.get()` + `entity_tag_assignments.list()` API
- **Metadata write**: SQL `ALTER TABLE` / `COMMENT ON TABLE` via Statement Execution API
- **Tag governance**: tags prefixed `gov_*` are read-only in the UI; user tags are editable
- **Certification**: driven by `certified`, `certified_by`, `certification_date` tags

## Prerequisites

1. **Databricks workspace** with Unity Catalog enabled
2. **Databricks CLI** installed on your local machine and configured with an admin profile (workspace admin + ability to create service principals). See [Install the Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html)
3. **Python 3.9+** on your local machine (used by the bootstrap script)

The bootstrap script must be run from your local machine — it uses the Databricks CLI and REST APIs to create the SQL warehouse, service principals, groups, demo data, and grants.

## Quick Start

### 1. Clone and configure

```bash
git clone <this-repo>
cd business-glossary-editor
```

### 2. Run the bootstrap script (from repo root)

This single command does everything end-to-end:
1. Finds or creates a SQL Warehouse
2. Creates 3 service principals + account groups
3. Generates PATs for each SP
4. Creates demo schemas, tables, sample data, tags, and grants
5. Updates `databricks.yml` with your app name
6. Deploys the app

**Option A — With a workspace URL (no prior setup needed):**

```bash
./setup/bootstrap.sh --host https://my-workspace.cloud.databricks.com
```

This creates a CLI profile automatically and opens your browser for OAuth login.

**Option B — With an existing CLI profile:**

```bash
./setup/bootstrap.sh --profile my-workspace
```

**Options:**

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--host` | Either `--host` or `--profile` | — | Workspace URL — creates a CLI profile and triggers browser login |
| `--profile` | Either `--host` or `--profile` | — | Existing Databricks CLI profile with admin access |
| `--catalog` | No | `psk` | Unity Catalog catalog for demo schemas (must already exist) |
| `--app-name` | No | `business-glossary-editor` | Name for the Databricks App |

> **Catalog note:** The catalog must already exist — bootstrap creates schemas inside it but does not create the catalog itself. The app itself has no hardcoded catalog — it discovers everything dynamically via `owning_domain` tags.

**Examples:**

```bash
# First time — just pass your workspace URL
./setup/bootstrap.sh --host https://my-workspace.cloud.databricks.com

# With custom catalog and app name
./setup/bootstrap.sh --host https://my-workspace.cloud.databricks.com --catalog my_catalog --app-name metadata-editor-demo

# Reuse an existing profile
./setup/bootstrap.sh --profile my-workspace --app-name my-glossary-demo
```

That's it — once bootstrap finishes, the app is live. The URL is printed at the end.

To run the app locally (for development), paste the PERSONAS config block from the bootstrap output into `src/app.py`.

### 3. Redeploy (after code changes)

If you modify `src/app.py` and want to redeploy:

```bash
./deploy.sh --profile <your-profile>
```

No tokens needed — they're stored as Databricks secrets and configured as app resources by bootstrap.

### 4. Tear down

To destroy the app and clean up deployed resources:

```bash
databricks bundle destroy --profile <your-profile>
```

Run from the repo root. This deletes the **app only** and the uploaded workspace files. It does NOT delete the SQL warehouse, demo schemas/tables, service principals, or groups — those were created by `bootstrap.sh` and need to be cleaned up manually if desired.

### 5. Run locally (optional)

```bash
cd src
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Adapting to Your Environment

The demo ships with 3 personas (HR, Finance, Ops) and sample data. To use this with your own catalogs, schemas, roles, and data:

### Use your own catalog and tables

The app discovers tables **dynamically** — it queries `information_schema.table_tags` for tables tagged with the persona's `owning_domain` value. No tables are hardcoded. To onboard your own tables:

```sql
-- Tag any table so the app can discover it
ALTER TABLE your_catalog.your_schema.your_table
  SET TAGS ('owning_domain' = 'finance');
```

That's it. Any table with an `owning_domain` tag matching a persona's `owning_domain_tag` value will appear in that persona's view, as long as the persona's service principal has `SELECT` access.

### Bring your own roles and service principals

The app uses service principals (SPs) to enforce per-persona access. Each persona in `src/app.py` maps to one SP. To use your own:

1. **Create your SPs and groups** in your workspace (or reuse existing ones)
2. **Grant UC permissions** to each SP on the schemas it should access:
   ```sql
   GRANT USE CATALOG ON CATALOG <catalog> TO `<sp-application-id>`;
   GRANT USE SCHEMA ON SCHEMA <catalog>.<schema> TO `<sp-application-id>`;
   GRANT SELECT, MODIFY ON SCHEMA <catalog>.<schema> TO `<sp-application-id>`;
   GRANT APPLY TAG ON SCHEMA <catalog>.<schema> TO `<sp-application-id>`;
   ```
3. **Update the `PERSONAS` dict** in `src/app.py` — each entry needs:

   | Field | Description |
   |-------|-------------|
   | `token_env` | Environment variable name for the SP's PAT (stored as a Databricks secret) |
   | `group` | Group name (for display/audit purposes) |
   | `domain` | Human-readable domain label shown in the UI |
   | `owning_domain_tag` | Value to match against the `owning_domain` tag on tables |

4. **Store SP tokens as secrets** and configure them as app resources (see bootstrap.sh steps 5-6 for the pattern)

You can add more than 3 personas — just add entries to the `PERSONAS` dict.

### Change the audit table location

The audit trail writes to `psk.business_glossary_audit.change_log` by default. To use your own catalog:

1. Create the audit schema and table in your catalog (the app auto-creates the table on first write if the schema exists)
2. Update `AUDIT_TABLE` in `src/app.py` (line 347):
   ```python
   AUDIT_TABLE = "your_catalog.business_glossary_audit.change_log"
   ```
3. Grant each SP `USE SCHEMA` + `SELECT, MODIFY` on the audit schema

### Change the governed tag prefix

Tags prefixed with `gov_` are treated as read-only (governance-controlled) in the UI. If your organization uses a different prefix:

Update `GOV_TAG_PREFIX` in `src/app.py`:
```python
GOV_TAG_PREFIX = "gov_"  # change to match your convention
```

### Summary of what to customize

| What | Where | Default | Notes |
|------|-------|---------|-------|
| Catalog | `bootstrap.sh --catalog` | `psk` | Only used for demo data setup; app discovers dynamically |
| App name | `bootstrap.sh --app-name` | `business-glossary-editor` | Also updates `databricks.yml` |
| Personas / SPs | `src/app.py` `PERSONAS` dict | 3 demo personas | Add/remove/rename as needed |
| Audit table | `src/app.py` `AUDIT_TABLE` | `psk.business_glossary_audit.change_log` | Change catalog prefix |
| Governed tag prefix | `src/app.py` `GOV_TAG_PREFIX` | `gov_` | Read-only tags in the UI |
| Tables to manage | Tag your tables | Demo tables | `ALTER TABLE ... SET TAGS ('owning_domain' = '...')` |

## Demo Data

The bootstrap script creates:

| Schema | Tables | Domain |
|--------|--------|--------|
| `hr_metadata_demo` | `employees`, `performance_reviews` | human_resources |
| `finance_metadata_demo` | `transactions`, `department_budgets` | finance |
| `ops_metadata_demo` | `supply_chain`, `equipment_inventory` | operations |

Each table has:
- **Table/column descriptions** (via `COMMENT ON TABLE` / `ALTER COLUMN COMMENT`)
- **Governed tags** (`gov_data_classification`, `gov_retention_policy`, `gov_compliance_framework`, `gov_sensitivity`, `gov_pii_type`) — read-only in the app
- **User tags** (`business_owner`, `data_quality_score`, `owning_domain`, `update_frequency`) — editable
- **Certification tags** on select tables (`certified`, `certified_by`, `certification_date`)

## UC Grants

The bootstrap script grants UC permissions **directly to each service principal** (by `application_id`). This is done automatically — no manual grants needed.

Each SP gets these grants on its assigned schema:

```sql
GRANT USE CATALOG ON CATALOG <catalog> TO `<sp-application-id>`;
GRANT USE SCHEMA ON SCHEMA <catalog>.<schema> TO `<sp-application-id>`;
GRANT SELECT, MODIFY ON SCHEMA <catalog>.<schema> TO `<sp-application-id>`;
GRANT APPLY TAG ON SCHEMA <catalog>.<schema> TO `<sp-application-id>`;
```

Plus audit schema access for all SPs.

> **Note for production use:** Databricks recommends managing permissions via **account-level groups** rather than direct SP grants. Create groups (e.g., `data-stewards-hr`), add SPs to them, and grant to the groups. The bootstrap uses direct SP grants for simplicity since account-level group management requires account admin API access which varies by workspace configuration.

## Project Structure

```
business-glossary-editor/
├── databricks.yml          # DABs config for deployment
├── deploy.sh               # Redeploy after code changes
├── README.md
├── src/
│   ├── app.py              # Main Streamlit app
│   ├── app.yaml            # Databricks App manifest
│   └── requirements.txt    # Python dependencies
└── setup/
    ├── bootstrap.sh         # One-time setup: warehouse, SPs, demo data, deploy
    └── setup_demo.sql       # Schema/table/tag creation SQL (used by bootstrap)
```
