
CREATE TABLE jobs (
	type VARCHAR(64) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	payload JSONB NOT NULL, 
	requested_by UUID NOT NULL, 
	request_id UUID NOT NULL, 
	idempotency_key UUID NOT NULL, 
	request_hash VARCHAR(64) NOT NULL, 
	retry_of UUID, 
	processed INTEGER DEFAULT '0' NOT NULL, 
	event_seq INTEGER DEFAULT '0' NOT NULL, 
	recoveries INTEGER DEFAULT '0' NOT NULL, 
	available_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	heartbeat_at TIMESTAMP WITH TIME ZONE, 
	deadline_at TIMESTAMP WITH TIME ZONE, 
	cancel_requested BOOLEAN DEFAULT 'false' NOT NULL, 
	provider_outcome_unknown BOOLEAN DEFAULT 'false' NOT NULL, 
	error_code VARCHAR(64), 
	result_ref JSONB, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id), 
	FOREIGN KEY(workspace_id, project_id, retry_of) REFERENCES jobs (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (project_id, idempotency_key), 
	CHECK (status IN ('queued','running','retry_wait','succeeded','partial','failed','canceled')), 
	CHECK (processed >= 0 AND event_seq >= 0 AND recoveries >= 0), 
	FOREIGN KEY(requested_by) REFERENCES users (id)
)

;
CREATE INDEX ix_jobs_recovery ON jobs (status, available_at);

CREATE TABLE job_steps (
	job_id UUID NOT NULL, 
	step_key VARCHAR(64) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	attempts INTEGER DEFAULT '1' NOT NULL, 
	lease_token UUID, 
	lease_until TIMESTAMP WITH TIME ZONE, 
	input_hash VARCHAR(64) NOT NULL, 
	error_code VARCHAR(64), 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	UNIQUE (job_id, step_key), 
	CHECK (status IN ('queued','running','retry_wait','succeeded','partial','failed','canceled'))
)

;


CREATE TABLE job_events (
	job_id UUID NOT NULL, 
	seq INTEGER NOT NULL, 
	event_type VARCHAR(64) NOT NULL, 
	payload JSONB NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	UNIQUE (job_id, seq)
)

;


CREATE TABLE outbox (
	job_id UUID NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	attempts INTEGER DEFAULT '0' NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id)
)

;
CREATE INDEX ix_outbox_unpublished ON outbox (published_at, created_at);

CREATE TABLE schedules (
	requested_by UUID NOT NULL, 
	job JSONB NOT NULL, 
	interval_seconds INTEGER NOT NULL, 
	timezone VARCHAR(64) NOT NULL, 
	next_run_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	enabled BOOLEAN DEFAULT 'false' NOT NULL, 
	version INTEGER DEFAULT '1' NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id), 
	CHECK (interval_seconds BETWEEN 60 AND 2678400), 
	FOREIGN KEY(requested_by) REFERENCES users (id)
)

;
CREATE INDEX ix_schedules_due ON schedules (enabled, next_run_at);