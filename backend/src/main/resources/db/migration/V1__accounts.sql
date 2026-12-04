CREATE TABLE diary_accounts.users (
    id text PRIMARY KEY,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL
);
CREATE TABLE diary_accounts.sessions (
    id uuid PRIMARY KEY,
    user_id text NOT NULL REFERENCES diary_accounts.users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX sessions_expiry_idx ON diary_accounts.sessions(expires_at);
CREATE TABLE diary_accounts.refresh_tokens (
    digest text PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES diary_accounts.sessions(id) ON DELETE CASCADE,
    consumed boolean NOT NULL DEFAULT false
);
CREATE INDEX refresh_session_idx ON diary_accounts.refresh_tokens(session_id);
CREATE TABLE diary_accounts.signing_keys (
    kid text PRIMARY KEY,
    private_jwk text NOT NULL
);
