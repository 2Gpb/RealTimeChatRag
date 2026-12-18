CREATE TABLE IF NOT EXISTS accounts (
    tenant_id text PRIMARY KEY,
    name text NOT NULL,
    plan text NOT NULL,
    region text NOT NULL,
    storage_used_gib integer NOT NULL CHECK (storage_used_gib >= 0),
    storage_limit_gib integer NOT NULL CHECK (storage_limit_gib > 0)
);

CREATE TABLE IF NOT EXISTS identities (
    user_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES accounts,
    role text NOT NULL,
    UNIQUE (user_id, tenant_id)
);

CREATE TABLE IF NOT EXISTS service_statuses (
    service_id text NOT NULL,
    region text NOT NULL,
    status text NOT NULL,
    incident_id text,
    description text NOT NULL,
    PRIMARY KEY (service_id, region)
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id text PRIMARY KEY,
    user_id text NOT NULL,
    tenant_id text NOT NULL,
    service_id text NOT NULL,
    subject text NOT NULL,
    description text NOT NULL,
    priority text NOT NULL,
    status text NOT NULL,
    idempotency_key text,
    FOREIGN KEY (user_id, tenant_id) REFERENCES identities (user_id, tenant_id),
    UNIQUE (user_id, idempotency_key)
);
