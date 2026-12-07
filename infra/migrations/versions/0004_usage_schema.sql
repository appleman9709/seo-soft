-- Frozen T03 schema, generated from reviewed typed models.

CREATE TABLE provider_fixture_receipts (
	client_reference UUID NOT NULL, 
	attempts INTEGER NOT NULL, 
	observation JSONB NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id), 
	UNIQUE (project_id, client_reference)
)

;

CREATE TABLE usage_notices (
	scope_kind VARCHAR(16) NOT NULL, 
	month_utc DATE NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	threshold INTEGER NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id), 
	UNIQUE (project_id, month_utc, mode, scope_kind, threshold), 
	CHECK (threshold IN (80,100)), 
	CHECK (scope_kind IN ('workspace','project') AND mode='synthetic')
)

;

CREATE TABLE provider_calls (
	job_id UUID NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	attempts INTEGER DEFAULT '1' NOT NULL, 
	reconcile_attempts INTEGER DEFAULT '0' NOT NULL, 
	refreshed BOOLEAN DEFAULT 'false' NOT NULL, 
	receipt_key VARCHAR(128), 
	sent_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	UNIQUE (job_id), 
	CHECK (status IN ('prepared','unknown','rejected','settled'))
)

;

CREATE TABLE usage_ledger (
	job_id UUID NOT NULL, 
	provider VARCHAR(64) NOT NULL, 
	model VARCHAR(80) NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	month_utc DATE NOT NULL, 
	receipt_key VARCHAR(128), 
	rate_version VARCHAR(80) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	actual_usd NUMERIC(18, 6), 
	units INTEGER DEFAULT '0' NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	UNIQUE (job_id), 
	UNIQUE (project_id, provider, receipt_key), 
	CHECK (actual_usd IS NULL OR actual_usd >= 0), 
	CHECK (mode='synthetic'), 
	CHECK (state IN ('reserved','unknown','settled','released'))
)

;

CREATE TABLE usage_quotes (
	request JSONB NOT NULL, 
	request_hash VARCHAR(64) NOT NULL, 
	rate_card JSONB NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	estimate_high_usd NUMERIC(18, 6) NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	month_utc DATE NOT NULL, 
	consumed_by UUID, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id), 
	FOREIGN KEY(workspace_id, project_id, consumed_by) REFERENCES jobs (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	CHECK (estimate_high_usd >= 0), 
	CHECK (mode='synthetic')
)

;

CREATE TABLE usage_reservations (
	job_id UUID NOT NULL, 
	quote_id UUID NOT NULL, 
	month_utc DATE NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	reserved_usd NUMERIC(18, 6) NOT NULL, 
	actual_usd NUMERIC(18, 6), 
	status VARCHAR(16) NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, quote_id) REFERENCES usage_quotes (workspace_id, project_id, id), 
	UNIQUE (job_id), 
	UNIQUE (quote_id), 
	CHECK (reserved_usd >= 0 AND (actual_usd IS NULL OR actual_usd >= 0)), 
	CHECK (status IN ('reserved','unknown','settled','released')), 
	CHECK (mode='synthetic')
)

;
CREATE INDEX ix_usage_exposure ON usage_reservations (workspace_id, mode, status, month_utc);