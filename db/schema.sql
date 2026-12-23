-- Earshot schema for PostgreSQL 15+ (Cloud SQL). Run as the schema owner, not as earshot_app.
-- The application connects as earshot_app, which does NOT own the tables, so every
-- row-level-security policy below applies to it.

DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'earshot_app') THEN
    CREATE ROLE earshot_app LOGIN;   -- password is set at deploy time
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS tenants (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug       text NOT NULL UNIQUE,
  name       text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS users (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES tenants(id),
  email         text NOT NULL UNIQUE,
  full_name     text NOT NULL,
  role          text NOT NULL CHECK (role IN ('admin', 'manager', 'agent')),
  password_hash text NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id      uuid NOT NULL REFERENCES tenants(id),
  source         text NOT NULL,                 -- 'api', 'bucket_import', 'mysql_crm'
  external_id    text NOT NULL,                 -- the caller's id; makes ingestion idempotent
  agent          text NOT NULL,
  customer       text NOT NULL,
  channel        text NOT NULL CHECK (channel IN ('call', 'chat', 'email')),
  started_at     timestamptz NOT NULL,
  duration_s     integer NOT NULL CHECK (duration_s >= 0),
  transcript_uri text NOT NULL,                 -- gs:// object; the text itself is not stored here
  status         text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'done', 'failed')),
  attempts       integer NOT NULL DEFAULT 0,
  last_error     text,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, source, external_id)
);

CREATE TABLE IF NOT EXISTS analyses (
  conversation_id uuid PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
  tenant_id       uuid NOT NULL REFERENCES tenants(id),
  sentiment       numeric(4,3) NOT NULL CHECK (sentiment BETWEEN -1 AND 1),
  intent          text NOT NULL,
  churn_risk      text NOT NULL CHECK (churn_risk IN ('low', 'medium', 'high')),
  quality_score   smallint NOT NULL CHECK (quality_score BETWEEN 0 AND 100),
  summary         text NOT NULL,
  next_action     text NOT NULL,
  model           text NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS signals (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id       uuid NOT NULL REFERENCES tenants(id),
  conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  kind            text NOT NULL CHECK (kind IN
                    ('objection', 'churn', 'buying', 'competitor', 'pain_point', 'compliance')),
  label           text NOT NULL,
  quote           text NOT NULL
);

-- One row per tenant/day/agent/channel, maintained by complete_analysis() in the same
-- transaction as the analysis, so dashboards never aggregate raw conversations.
CREATE TABLE IF NOT EXISTS daily_stats (
  tenant_id     uuid NOT NULL REFERENCES tenants(id),
  day           date NOT NULL,
  agent         text NOT NULL,
  channel       text NOT NULL,
  conversations integer NOT NULL,
  duration_s    bigint NOT NULL,
  sentiment_sum numeric NOT NULL,
  quality_sum   bigint NOT NULL,
  high_churn    integer NOT NULL,
  PRIMARY KEY (tenant_id, day, agent, channel)
);

CREATE TABLE IF NOT EXISTS daily_signals (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  day       date NOT NULL,
  agent     text NOT NULL,
  kind      text NOT NULL,
  label     text NOT NULL,
  mentions  integer NOT NULL,
  PRIMARY KEY (tenant_id, day, agent, kind, label)
);

-- Transactional outbox: the event is committed with the conversation, then published.
CREATE TABLE IF NOT EXISTS outbox (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  payload      jsonb NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz
);

CREATE TABLE IF NOT EXISTS sync_state (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  source    text NOT NULL,
  watermark bigint NOT NULL,
  PRIMARY KEY (tenant_id, source)
);

CREATE INDEX IF NOT EXISTS conversations_feed_idx  ON conversations (tenant_id, started_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS conversations_agent_idx ON conversations (tenant_id, agent, started_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS signals_conv_idx        ON signals (conversation_id);
CREATE INDEX IF NOT EXISTS outbox_pending_idx      ON outbox (id) WHERE published_at IS NULL;

-- ------------------------------------------------------------------ tenant isolation
-- Policies read the tenant from a transaction-local setting. If it is missing the
-- comparison is NULL and no row is visible: the failure mode is "nothing", not "everything".
CREATE OR REPLACE FUNCTION current_tenant() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid $$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['users', 'conversations', 'analyses', 'signals', 'daily_stats',
                           'daily_signals', 'sync_state'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = (SELECT current_tenant()))
                    WITH CHECK (tenant_id = (SELECT current_tenant()))', t);
  END LOOP;
END $$;

-- Login happens before a tenant is known, so this one lookup runs with the owner's rights.
CREATE OR REPLACE FUNCTION find_login(p_email text)
RETURNS TABLE (id uuid, tenant_id uuid, tenant_name text, full_name text, role text, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT u.id, u.tenant_id, t.name, u.full_name, u.role, u.password_hash
     FROM users u JOIN tenants t ON t.id = u.tenant_id
    WHERE u.email = lower(p_email) $$;

-- ------------------------------------------------------------------ stored procedures
-- Records one analysis exactly once. Pub/Sub may deliver a message twice or to two workers at
-- the same time; the row lock makes them take turns and the status check drops the second one.
CREATE OR REPLACE FUNCTION complete_analysis(
  p_conversation uuid, p_sentiment numeric, p_intent text, p_churn text, p_quality integer,
  p_summary text, p_next_action text, p_model text, p_signals jsonb)
RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE c conversations%ROWTYPE;
BEGIN
  SELECT * INTO c FROM conversations WHERE id = p_conversation FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'conversation % not found for this tenant', p_conversation USING ERRCODE = 'no_data_found';
  END IF;
  IF c.status = 'done' THEN
    RETURN false;
  END IF;

  INSERT INTO analyses (conversation_id, tenant_id, sentiment, intent, churn_risk, quality_score,
                        summary, next_action, model)
  VALUES (c.id, c.tenant_id, p_sentiment, p_intent, p_churn, p_quality, p_summary, p_next_action, p_model);

  INSERT INTO signals (tenant_id, conversation_id, kind, label, quote)
  SELECT c.tenant_id, c.id, s.kind, s.label, s.quote
    FROM jsonb_to_recordset(p_signals) AS s(kind text, label text, quote text);

  INSERT INTO daily_stats AS d (tenant_id, day, agent, channel, conversations, duration_s,
                                sentiment_sum, quality_sum, high_churn)
  VALUES (c.tenant_id, (c.started_at AT TIME ZONE 'UTC')::date, c.agent, c.channel, 1, c.duration_s,
          p_sentiment, p_quality, (p_churn = 'high')::int)
  ON CONFLICT (tenant_id, day, agent, channel) DO UPDATE SET
    conversations = d.conversations + 1,
    duration_s    = d.duration_s    + EXCLUDED.duration_s,
    sentiment_sum = d.sentiment_sum + EXCLUDED.sentiment_sum,
    quality_sum   = d.quality_sum   + EXCLUDED.quality_sum,
    high_churn    = d.high_churn    + EXCLUDED.high_churn;

  INSERT INTO daily_signals AS d (tenant_id, day, agent, kind, label, mentions)
  SELECT c.tenant_id, (c.started_at AT TIME ZONE 'UTC')::date, c.agent, s.kind, s.label, count(*)
    FROM jsonb_to_recordset(p_signals) AS s(kind text, label text, quote text)
   GROUP BY s.kind, s.label
   ORDER BY s.kind, s.label            -- same lock order in every worker, so no deadlocks
  ON CONFLICT (tenant_id, day, agent, kind, label) DO UPDATE SET mentions = d.mentions + EXCLUDED.mentions;

  UPDATE conversations SET status = 'done', last_error = NULL WHERE id = c.id;
  RETURN true;
END $$;

-- Rebuilds the rollup from source rows (backfills, or a check that the rollup never drifted).
CREATE OR REPLACE PROCEDURE rebuild_rollups() LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM daily_stats   WHERE tenant_id = current_tenant();
  DELETE FROM daily_signals WHERE tenant_id = current_tenant();
  INSERT INTO daily_stats
  SELECT c.tenant_id, (c.started_at AT TIME ZONE 'UTC')::date, c.agent, c.channel, count(*),
         sum(c.duration_s), sum(a.sentiment), sum(a.quality_score),
         count(*) FILTER (WHERE a.churn_risk = 'high')
    FROM conversations c JOIN analyses a ON a.conversation_id = c.id
   WHERE c.tenant_id = current_tenant()
   GROUP BY 1, 2, 3, 4;
  INSERT INTO daily_signals
  SELECT c.tenant_id, (c.started_at AT TIME ZONE 'UTC')::date, c.agent, s.kind, s.label, count(*)
    FROM signals s JOIN conversations c ON c.id = s.conversation_id
   WHERE c.tenant_id = current_tenant()
   GROUP BY 1, 2, 3, 4, 5;
END $$;

-- ------------------------------------------------------------------ least privilege
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM earshot_app;
GRANT USAGE ON SCHEMA public TO earshot_app;
GRANT SELECT ON tenants, users TO earshot_app;
GRANT SELECT, INSERT, UPDATE ON conversations, sync_state, outbox TO earshot_app;
GRANT SELECT, INSERT ON analyses, signals TO earshot_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON daily_stats, daily_signals TO earshot_app;
REVOKE EXECUTE ON FUNCTION find_login(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_login(text) TO earshot_app;
