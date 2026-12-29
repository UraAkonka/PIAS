-- Database per service (ADR-003): nine logical databases, one role each.
-- Only the role of a service has access to its own database; no cross-database grants.
CREATE ROLE ias_catalog   LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_inventory LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_customers LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_configurator LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_orders    LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_assembly  LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_analytics LOGIN PASSWORD 'ias-pg';
CREATE ROLE ias_audit     LOGIN PASSWORD 'ias-pg';

CREATE DATABASE catalog      OWNER ias_catalog;
CREATE DATABASE inventory    OWNER ias_inventory;
CREATE DATABASE customers    OWNER ias_customers;
CREATE DATABASE configurator OWNER ias_configurator;
CREATE DATABASE orders       OWNER ias_orders;
CREATE DATABASE assembly     OWNER ias_assembly;
CREATE DATABASE analytics    OWNER ias_analytics;
CREATE DATABASE audit        OWNER ias_audit;

-- Revoke public schema creation rights (least privilege, NFR-04)
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
