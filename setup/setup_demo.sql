-- ============================================================
-- Business Definition Editor — Demo Data Setup
-- Creates 3 schemas (HR, Finance, Ops) with 2 tables each,
-- sample data, descriptions, governed tags, and user tags.
-- Run via setup_demo.sh or paste into a Databricks SQL editor.
-- ============================================================

-- ============================================================
-- 1. CREATE SCHEMAS
-- ============================================================

CREATE SCHEMA IF NOT EXISTS psk.hr_metadata_demo
COMMENT 'HR domain tables for the Business Definition Editor demo';

CREATE SCHEMA IF NOT EXISTS psk.finance_metadata_demo
COMMENT 'Finance domain tables for the Business Definition Editor demo';

CREATE SCHEMA IF NOT EXISTS psk.ops_metadata_demo
COMMENT 'Operations domain tables for the Business Definition Editor demo';

-- ============================================================
-- 2. CREATE TABLES — HR Domain
-- ============================================================

CREATE OR REPLACE TABLE psk.hr_metadata_demo.employees (
  employee_id INT COMMENT 'Unique employee identifier assigned at hire',
  full_name STRING COMMENT 'Employee legal full name as on file',
  ssn STRING COMMENT 'Social security number (9-digit, formatted XXX-XX-XXXX)',
  department STRING COMMENT 'Department code the employee is assigned to',
  salary DECIMAL(10,2) COMMENT 'Annual base compensation in USD',
  hire_date DATE COMMENT 'Original date of hire',
  email STRING COMMENT 'Corporate email address',
  title STRING COMMENT 'Current job title'
)
COMMENT 'Core employee records including personal details, department assignment, and compensation';

INSERT INTO psk.hr_metadata_demo.employees VALUES
  (1, 'Alice Johnson', '123-45-6789', 'Engineering', 145000.00, '2019-03-15', 'alice.johnson@acme.com', 'Senior Engineer'),
  (2, 'Bob Smith', '234-56-7890', 'HR', 95000.00, '2020-07-01', 'bob.smith@acme.com', 'HR Business Partner'),
  (3, 'Carol Davis', '345-67-8901', 'Finance', 125000.00, '2018-11-20', 'carol.davis@acme.com', 'Financial Analyst'),
  (4, 'David Lee', '456-78-9012', 'Operations', 110000.00, '2021-01-10', 'david.lee@acme.com', 'Operations Manager'),
  (5, 'Eva Martinez', '567-89-0123', 'Engineering', 155000.00, '2017-06-05', 'eva.martinez@acme.com', 'Staff Engineer'),
  (6, 'Frank Wilson', '678-90-1234', 'HR', 85000.00, '2022-02-14', 'frank.wilson@acme.com', 'Recruiter');

CREATE OR REPLACE TABLE psk.hr_metadata_demo.performance_reviews (
  review_id INT COMMENT 'Unique identifier for each review record',
  employee_id INT COMMENT 'Foreign key referencing employees.employee_id',
  review_date DATE COMMENT 'Date the review was conducted',
  reviewer STRING COMMENT 'Name of the reviewing manager',
  rating STRING COMMENT 'Performance rating (Exceeds, Meets, Below, Needs Improvement)',
  comments STRING COMMENT 'Free-text manager feedback and development notes',
  quarter INT COMMENT 'Fiscal quarter (1-4) when the review was completed'
)
COMMENT 'Quarterly performance review scores and manager feedback for all employees';

INSERT INTO psk.hr_metadata_demo.performance_reviews VALUES
  (1, 1, '2024-03-30', 'Sarah Chen', 'Exceeds', 'Consistently delivers ahead of schedule', 1),
  (2, 2, '2024-03-30', 'Mike Ross', 'Meets', 'Solid partnership with business teams', 1),
  (3, 3, '2024-03-30', 'Sarah Chen', 'Exceeds', 'Identified $2M in cost savings', 1),
  (4, 4, '2024-03-30', 'Alex Kumar', 'Meets', 'Improved warehouse throughput by 15%', 1),
  (5, 5, '2024-06-30', 'Sarah Chen', 'Exceeds', 'Led migration to new platform', 2),
  (6, 6, '2024-06-30', 'Mike Ross', 'Needs Improvement', 'Pipeline velocity below target', 2);

-- ============================================================
-- 3. CREATE TABLES — Finance Domain
-- ============================================================

CREATE OR REPLACE TABLE psk.finance_metadata_demo.transactions (
  transaction_id INT COMMENT 'Unique transaction identifier',
  department STRING COMMENT 'Originating department for the transaction',
  amount DECIMAL(12,2) COMMENT 'Transaction amount in USD (positive = debit, negative = credit)',
  transaction_date DATE COMMENT 'Date the transaction was recorded',
  description STRING COMMENT 'Brief description of the transaction purpose',
  approved_by STRING COMMENT 'Name of the approving manager or officer',
  cost_center STRING COMMENT 'Cost center code for budget allocation (format: CC-XXXX)'
)
COMMENT 'All financial transactions including approvals and cost center allocation';

INSERT INTO psk.finance_metadata_demo.transactions VALUES
  (1001, 'Engineering', 75000.00, '2024-01-15', 'Cloud infrastructure Q1', 'Sarah Chen', 'CC-1001'),
  (1002, 'HR', 12000.00, '2024-01-20', 'Recruiting platform license', 'Mike Ross', 'CC-2001'),
  (1003, 'Operations', 45000.00, '2024-02-01', 'Warehouse equipment upgrade', 'Alex Kumar', 'CC-3001'),
  (1004, 'Finance', 8500.00, '2024-02-10', 'Audit software renewal', 'Carol Davis', 'CC-4001'),
  (1005, 'Engineering', 120000.00, '2024-03-01', 'New developer workstations', 'Sarah Chen', 'CC-1001'),
  (1006, 'Operations', 32000.00, '2024-03-15', 'Fleet maintenance Q1', 'Alex Kumar', 'CC-3002');

CREATE OR REPLACE TABLE psk.finance_metadata_demo.department_budgets (
  budget_id INT COMMENT 'Unique budget line item identifier',
  department STRING COMMENT 'Department name this budget is allocated to',
  fiscal_year INT COMMENT 'Fiscal year for the budget period',
  allocated DECIMAL(12,2) COMMENT 'Total budget allocated in USD',
  spent DECIMAL(12,2) COMMENT 'Amount spent to date in USD',
  remaining DECIMAL(12,2) COMMENT 'Remaining budget (allocated minus spent) in USD'
)
COMMENT 'Annual budget allocations by department with spend tracking';

INSERT INTO psk.finance_metadata_demo.department_budgets VALUES
  (1, 'Engineering', 2024, 2000000.00, 1450000.00, 550000.00),
  (2, 'HR', 2024, 500000.00, 320000.00, 180000.00),
  (3, 'Operations', 2024, 1500000.00, 980000.00, 520000.00),
  (4, 'Finance', 2024, 300000.00, 210000.00, 90000.00),
  (5, 'Engineering', 2025, 2200000.00, 195000.00, 2005000.00),
  (6, 'HR', 2025, 550000.00, 50000.00, 500000.00);

-- ============================================================
-- 4. CREATE TABLES — Operations Domain
-- ============================================================

CREATE OR REPLACE TABLE psk.ops_metadata_demo.supply_chain (
  shipment_id INT COMMENT 'Unique shipment tracking identifier',
  vendor STRING COMMENT 'Supplier or vendor company name',
  warehouse STRING COMMENT 'Destination warehouse code (e.g., WH-EAST-01)',
  item STRING COMMENT 'Item description or SKU name',
  quantity INT COMMENT 'Number of units in the shipment',
  ship_date DATE COMMENT 'Date the shipment was dispatched',
  status STRING COMMENT 'Current shipment status (In Transit, Delivered, Delayed, Cancelled)',
  region STRING COMMENT 'Geographic region for the shipment destination'
)
COMMENT 'Supply chain logistics tracking from vendor to warehouse';

INSERT INTO psk.ops_metadata_demo.supply_chain VALUES
  (5001, 'Acme Supplies', 'WH-EAST-01', 'Industrial Bearings', 500, '2024-03-01', 'Delivered', 'US-East'),
  (5002, 'Global Parts Co', 'WH-WEST-01', 'Hydraulic Pumps', 120, '2024-03-05', 'In Transit', 'US-West'),
  (5003, 'Acme Supplies', 'WH-EAST-02', 'Steel Plates', 1000, '2024-03-10', 'Delivered', 'US-East'),
  (5004, 'Pacific Materials', 'WH-WEST-01', 'Copper Wiring', 2000, '2024-03-12', 'Delayed', 'US-West'),
  (5005, 'Northern Logistics', 'WH-CENT-01', 'Conveyor Belts', 50, '2024-03-15', 'In Transit', 'US-Central'),
  (5006, 'Global Parts Co', 'WH-EAST-01', 'Motor Assemblies', 200, '2024-03-20', 'Delivered', 'US-East');

CREATE OR REPLACE TABLE psk.ops_metadata_demo.equipment_inventory (
  asset_id INT COMMENT 'Unique asset identifier in the equipment registry',
  asset_name STRING COMMENT 'Descriptive name of the equipment or asset',
  location STRING COMMENT 'Current physical location or facility code',
  purchase_date DATE COMMENT 'Original purchase or acquisition date',
  maintenance_due DATE COMMENT 'Next scheduled maintenance date',
  status STRING COMMENT 'Current status (Active, Maintenance, Decommissioned, On Order)',
  cost DECIMAL(10,2) COMMENT 'Original purchase cost in USD'
)
COMMENT 'Physical asset and equipment registry with maintenance schedules';

INSERT INTO psk.ops_metadata_demo.equipment_inventory VALUES
  (9001, 'CNC Milling Machine', 'Plant-A', '2020-06-15', '2024-06-15', 'Active', 85000.00),
  (9002, 'Forklift Model X200', 'WH-EAST-01', '2021-03-01', '2024-03-01', 'Maintenance', 45000.00),
  (9003, 'Industrial Robot Arm', 'Plant-B', '2022-01-10', '2025-01-10', 'Active', 120000.00),
  (9004, 'Packaging Line A', 'Plant-A', '2019-09-20', '2024-09-20', 'Active', 200000.00),
  (9005, 'Delivery Van #12', 'Fleet-Yard', '2023-05-01', '2024-11-01', 'Active', 38000.00),
  (9006, 'Server Rack R-42', 'DC-East', '2021-11-15', '2024-05-15', 'Decommissioned', 15000.00);

-- ============================================================
-- 5. TABLE-LEVEL TAGS — Governed (gov_*) + User
-- ============================================================

-- HR tables
ALTER TABLE psk.hr_metadata_demo.employees
  SET TAGS ('gov_data_classification' = 'pii', 'gov_retention_policy' = '7_years', 'gov_compliance_framework' = 'gdpr');
ALTER TABLE psk.hr_metadata_demo.employees
  SET TAGS ('business_owner' = 'sarah.chen', 'data_quality_score' = 'high', 'owning_domain' = 'human_resources', 'update_frequency' = 'daily');

ALTER TABLE psk.hr_metadata_demo.performance_reviews
  SET TAGS ('gov_data_classification' = 'confidential', 'gov_retention_policy' = '5_years', 'gov_compliance_framework' = 'internal_policy');
ALTER TABLE psk.hr_metadata_demo.performance_reviews
  SET TAGS ('business_owner' = 'mike.ross', 'data_quality_score' = 'high', 'owning_domain' = 'human_resources', 'update_frequency' = 'quarterly');

-- Finance tables
ALTER TABLE psk.finance_metadata_demo.transactions
  SET TAGS ('gov_data_classification' = 'cui', 'gov_retention_policy' = '10_years', 'gov_compliance_framework' = 'sox');
ALTER TABLE psk.finance_metadata_demo.transactions
  SET TAGS ('business_owner' = 'carol.davis', 'data_quality_score' = 'medium', 'owning_domain' = 'finance', 'update_frequency' = 'real_time');

ALTER TABLE psk.finance_metadata_demo.department_budgets
  SET TAGS ('gov_data_classification' = 'internal', 'gov_retention_policy' = '7_years', 'gov_compliance_framework' = 'sox');
ALTER TABLE psk.finance_metadata_demo.department_budgets
  SET TAGS ('business_owner' = 'carol.davis', 'data_quality_score' = 'medium', 'owning_domain' = 'finance', 'update_frequency' = 'monthly');

-- Ops tables
ALTER TABLE psk.ops_metadata_demo.supply_chain
  SET TAGS ('gov_data_classification' = 'internal', 'gov_retention_policy' = '3_years', 'gov_compliance_framework' = 'iso_27001');
ALTER TABLE psk.ops_metadata_demo.supply_chain
  SET TAGS ('business_owner' = 'alex.kumar', 'data_quality_score' = 'low', 'owning_domain' = 'operations', 'update_frequency' = 'daily');

ALTER TABLE psk.ops_metadata_demo.equipment_inventory
  SET TAGS ('gov_data_classification' = 'internal', 'gov_retention_policy' = '5_years', 'gov_compliance_framework' = 'iso_27001');
ALTER TABLE psk.ops_metadata_demo.equipment_inventory
  SET TAGS ('business_owner' = 'alex.kumar', 'data_quality_score' = 'low', 'owning_domain' = 'operations', 'update_frequency' = 'weekly');

-- ============================================================
-- 6. COLUMN-LEVEL TAGS — Governed + User
-- ============================================================

-- HR: employees — PII columns
ALTER TABLE psk.hr_metadata_demo.employees ALTER COLUMN ssn
  SET TAGS ('gov_pii_type' = 'ssn', 'gov_sensitivity' = 'high');
ALTER TABLE psk.hr_metadata_demo.employees ALTER COLUMN full_name
  SET TAGS ('gov_pii_type' = 'direct_identifier', 'gov_sensitivity' = 'high');
ALTER TABLE psk.hr_metadata_demo.employees ALTER COLUMN email
  SET TAGS ('gov_pii_type' = 'email', 'gov_sensitivity' = 'medium');
ALTER TABLE psk.hr_metadata_demo.employees ALTER COLUMN salary
  SET TAGS ('gov_sensitivity' = 'high');
ALTER TABLE psk.hr_metadata_demo.employees ALTER COLUMN employee_id
  SET TAGS ('gov_pii_type' = 'indirect_identifier', 'gov_sensitivity' = 'low');

-- HR: performance_reviews
ALTER TABLE psk.hr_metadata_demo.performance_reviews ALTER COLUMN rating
  SET TAGS ('gov_sensitivity' = 'high');
ALTER TABLE psk.hr_metadata_demo.performance_reviews ALTER COLUMN comments
  SET TAGS ('gov_sensitivity' = 'high');

-- Finance: transactions
ALTER TABLE psk.finance_metadata_demo.transactions ALTER COLUMN amount
  SET TAGS ('gov_sensitivity' = 'medium');
ALTER TABLE psk.finance_metadata_demo.transactions ALTER COLUMN approved_by
  SET TAGS ('gov_pii_type' = 'indirect_identifier', 'gov_sensitivity' = 'low');

-- Finance: department_budgets
ALTER TABLE psk.finance_metadata_demo.department_budgets ALTER COLUMN allocated
  SET TAGS ('gov_sensitivity' = 'medium');
ALTER TABLE psk.finance_metadata_demo.department_budgets ALTER COLUMN spent
  SET TAGS ('gov_sensitivity' = 'medium');

-- Ops: supply_chain — user tags on select columns
ALTER TABLE psk.ops_metadata_demo.supply_chain ALTER COLUMN vendor
  SET TAGS ('business_owner' = 'procurement_team');
ALTER TABLE psk.ops_metadata_demo.supply_chain ALTER COLUMN status
  SET TAGS ('business_owner' = 'logistics_team');

-- Ops: equipment_inventory
ALTER TABLE psk.ops_metadata_demo.equipment_inventory ALTER COLUMN status
  SET TAGS ('business_owner' = 'maintenance_team');
ALTER TABLE psk.ops_metadata_demo.equipment_inventory ALTER COLUMN cost
  SET TAGS ('gov_sensitivity' = 'medium');

-- ============================================================
-- 7. GRANTS — Service Principals
-- ============================================================
-- These use the existing SPs from the Genie Access Demo.
-- Run as admin (workspace owner or metastore admin).

-- HR SP (demo_hr_managers group)
GRANT USE CATALOG ON CATALOG psk TO `demo_hr_managers`;
GRANT USE SCHEMA ON SCHEMA psk.hr_metadata_demo TO `demo_hr_managers`;
GRANT SELECT, MODIFY ON SCHEMA psk.hr_metadata_demo TO `demo_hr_managers`;
GRANT APPLY TAG ON SCHEMA psk.hr_metadata_demo TO `demo_hr_managers`;

-- Finance SP (demo_finance_analysts group)
GRANT USE CATALOG ON CATALOG psk TO `demo_finance_analysts`;
GRANT USE SCHEMA ON SCHEMA psk.finance_metadata_demo TO `demo_finance_analysts`;
GRANT SELECT, MODIFY ON SCHEMA psk.finance_metadata_demo TO `demo_finance_analysts`;
GRANT APPLY TAG ON SCHEMA psk.finance_metadata_demo TO `demo_finance_analysts`;

-- Ops SP (demo_ops_leads group)
GRANT USE CATALOG ON CATALOG psk TO `demo_ops_leads`;
GRANT USE SCHEMA ON SCHEMA psk.ops_metadata_demo TO `demo_ops_leads`;
GRANT SELECT, MODIFY ON SCHEMA psk.ops_metadata_demo TO `demo_ops_leads`;
GRANT APPLY TAG ON SCHEMA psk.ops_metadata_demo TO `demo_ops_leads`;

-- Audit schema — all groups
GRANT USE SCHEMA ON SCHEMA psk.business_glossary_audit TO `demo_hr_managers`;
GRANT SELECT, MODIFY ON SCHEMA psk.business_glossary_audit TO `demo_hr_managers`;
GRANT USE SCHEMA ON SCHEMA psk.business_glossary_audit TO `demo_finance_analysts`;
GRANT SELECT, MODIFY ON SCHEMA psk.business_glossary_audit TO `demo_finance_analysts`;
GRANT USE SCHEMA ON SCHEMA psk.business_glossary_audit TO `demo_ops_leads`;
GRANT SELECT, MODIFY ON SCHEMA psk.business_glossary_audit TO `demo_ops_leads`;
