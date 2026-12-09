-- Immutable T06 DDL snapshot.

CREATE TABLE crawl_host_slots (
	hostname VARCHAR(253) NOT NULL, 
	next_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	lease_until TIMESTAMP WITH TIME ZONE NOT NULL, 
	token UUID NOT NULL, 
	PRIMARY KEY (hostname)
);

CREATE TABLE pages (
	normalized_url VARCHAR(8192) NOT NULL, 
	original_url VARCHAR(8192) NOT NULL, 
	url_hash VARCHAR(64) NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (project_id, url_hash)
);

CREATE TABLE crawl_runs (
	job_id UUID NOT NULL, 
	resumed_from_id UUID, 
	start_url VARCHAR(8192) NOT NULL, 
	hosts JSONB NOT NULL, 
	source VARCHAR(16) NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	limits JSONB NOT NULL, 
	robots JSONB DEFAULT '{}' NOT NULL, 
	bytes_received INTEGER DEFAULT '0' NOT NULL, 
	omitted INTEGER DEFAULT '0' NOT NULL, 
	errors INTEGER DEFAULT '0' NOT NULL, 
	frontier_count INTEGER DEFAULT '0' NOT NULL, 
	discovered INTEGER DEFAULT '0' NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, resumed_from_id) REFERENCES crawl_runs (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (job_id), 
	CHECK (bytes_received >= 0 AND omitted >= 0 AND errors >= 0)
);

CREATE TABLE crawl_frontier (
	run_id UUID NOT NULL, 
	url VARCHAR(8192) NOT NULL, 
	url_hash VARCHAR(64) NOT NULL, 
	fetch_url VARCHAR(8192) NOT NULL, 
	origin VARCHAR(300) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	state VARCHAR(16) DEFAULT 'queued' NOT NULL, 
	depth INTEGER NOT NULL, 
	attempts INTEGER DEFAULT '0' NOT NULL, 
	redirects INTEGER DEFAULT '0' NOT NULL, 
	optional BOOLEAN DEFAULT 'false' NOT NULL, 
	reason VARCHAR(64), 
	available_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	status_code INTEGER, 
	fetched_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, run_id) REFERENCES crawl_runs (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (run_id, kind, url_hash), 
	CHECK (state IN ('queued','done','blocked','failed','deferred')), 
	CHECK (kind IN ('robots','sitemap','page')), 
	CHECK (depth >= 0 AND attempts >= 0 AND redirects BETWEEN 0 AND 5)
);

CREATE INDEX ix_crawl_frontier_ready ON crawl_frontier (run_id, state, kind, available_at);

CREATE TABLE link_edges (
	run_id UUID NOT NULL, 
	source_page_id UUID NOT NULL, 
	target_page_id UUID, 
	target_url VARCHAR(8192) NOT NULL, 
	anchor VARCHAR(500) NOT NULL, 
	placement VARCHAR(16) NOT NULL, 
	rel JSONB NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	occurrences INTEGER NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, run_id) REFERENCES crawl_runs (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, source_page_id) REFERENCES pages (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, target_page_id) REFERENCES pages (workspace_id, project_id, id), 
	UNIQUE (run_id, fingerprint), 
	CHECK (occurrences > 0)
);

CREATE TABLE crawl_artifacts (
	frontier_id UUID NOT NULL, 
	attempt INTEGER NOT NULL, 
	state VARCHAR(16) NOT NULL, 
	ref JSONB NOT NULL, 
	body BYTEA, 
	status_code INTEGER NOT NULL, 
	content_type VARCHAR(128) NOT NULL, 
	headers JSONB NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, frontier_id) REFERENCES crawl_frontier (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (frontier_id, attempt), 
	CHECK (state IN ('prepared','sending','ready')), 
	CHECK (octet_length(body) <= 2097152)
);

CREATE TABLE page_snapshots (
	run_id UUID NOT NULL, 
	page_id UUID NOT NULL, 
	artifact_id UUID NOT NULL, 
	observations JSONB NOT NULL, 
	id UUID NOT NULL, 
	workspace_id UUID NOT NULL, 
	project_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, project_id, run_id) REFERENCES crawl_runs (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, page_id) REFERENCES pages (workspace_id, project_id, id), 
	FOREIGN KEY(workspace_id, project_id, artifact_id) REFERENCES crawl_artifacts (workspace_id, project_id, id), 
	UNIQUE (workspace_id, project_id, id), 
	UNIQUE (run_id, page_id)
);
