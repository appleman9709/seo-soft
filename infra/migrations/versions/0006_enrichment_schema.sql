-- Immutable T07 DDL snapshot.

CREATE TABLE crawl_enrichments (
	job_id UUID NOT NULL, 
	crawl_run_id UUID NOT NULL, 
	source_complete BOOLEAN NOT NULL, 
	candidates INTEGER NOT NULL, 
	selected INTEGER NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, crawl_run_id) REFERENCES crawl_runs (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (job_id), 
	CHECK (candidates >= 0 AND selected >= 0 AND selected <= candidates)
);

CREATE TABLE crawl_enrichment_items (
	enrichment_id UUID NOT NULL, 
	source_snapshot_id UUID NOT NULL, 
	method VARCHAR(16) NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	url VARCHAR(8192) NOT NULL, 
	template VARCHAR(128) NOT NULL, 
	reason VARCHAR(64) NOT NULL, 
	error_code VARCHAR(64), 
	observed_at TIMESTAMP WITH TIME ZONE, 
	result JSONB, 
	ref JSONB, 
	body BYTEA, 
	outcome VARCHAR(16), 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, enrichment_id) REFERENCES crawl_enrichments (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, source_snapshot_id) REFERENCES page_snapshots (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (enrichment_id, source_snapshot_id, method), 
	CHECK (method IN ('js','psi')), 
	CHECK (state IN ('queued','prepared','sending','succeeded','partial','failed','deferred')), 
	CHECK (octet_length(body) <= 2097152)
);

CREATE INDEX ix_enrichment_pending ON crawl_enrichment_items (enrichment_id, state);
