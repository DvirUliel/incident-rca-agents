CREATE TABLE investigations (
    id UUID PRIMARY KEY,
    alert TEXT NOT NULL,
    fired_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    error TEXT,
    -- The whole InvestigationResult; the list view reads the report fields out of it.
    result JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ
);

CREATE INDEX investigations_created_at_idx ON investigations (created_at DESC);
-- Startup looks for runs to resume; there are only ever a few, so keep the index small.
CREATE INDEX investigations_unfinished_idx ON investigations (created_at)
    WHERE status IN ('queued', 'running');

-- What the agents did, in order. Replayed to clients that connect late or reconnect.
CREATE TABLE investigation_events (
    id BIGSERIAL PRIMARY KEY,
    investigation_id UUID NOT NULL REFERENCES investigations (id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX investigation_events_by_investigation_idx
    ON investigation_events (investigation_id, id);
