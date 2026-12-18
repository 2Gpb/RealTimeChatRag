CREATE TABLE IF NOT EXISTS dialogs (
    user_id text NOT NULL,
    dialog_id text NOT NULL,
    PRIMARY KEY (user_id, dialog_id)
);

CREATE TABLE IF NOT EXISTS agent_requests (
    request_id uuid PRIMARY KEY,
    user_id text NOT NULL,
    dialog_id text NOT NULL,
    status text NOT NULL,
    trace jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, dialog_id) REFERENCES dialogs
);

CREATE TABLE IF NOT EXISTS messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id uuid NOT NULL REFERENCES agent_requests,
    role text NOT NULL,
    content text NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id uuid PRIMARY KEY,
    request_id uuid NOT NULL UNIQUE REFERENCES agent_requests,
    user_id text NOT NULL,
    dialog_id text NOT NULL,
    ticket jsonb NOT NULL,
    status text NOT NULL,
    confirmation_key text,
    ticket_id text,
    UNIQUE (user_id, confirmation_key),
    FOREIGN KEY (user_id, dialog_id) REFERENCES dialogs
);

CREATE TABLE IF NOT EXISTS memories (
    user_id text NOT NULL,
    memory_key text NOT NULL,
    memory_id uuid NOT NULL UNIQUE,
    value text NOT NULL,
    is_active boolean NOT NULL DEFAULT TRUE,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, memory_key)
);
