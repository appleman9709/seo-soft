-- Immutable T08 DDL snapshot. Existing discovery provenance stays unknown.
ALTER TABLE crawl_frontier ADD COLUMN discovery VARCHAR(16);


CREATE TABLE audit_runs (
	job_id UUID NOT NULL,
	crawl_run_id UUID NOT NULL,
	enrichment_id UUID,
	resumed_from_id UUID,
	registry_version VARCHAR(64) NOT NULL,
	mode VARCHAR(16) NOT NULL,
	source_complete BOOLEAN NOT NULL,
	subjects INTEGER NOT NULL,
	expected INTEGER NOT NULL,
	rules_snapshot JSONB NOT NULL,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id, job_id) REFERENCES jobs (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, crawl_run_id) REFERENCES crawl_runs (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, enrichment_id) REFERENCES crawl_enrichments (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, resumed_from_id) REFERENCES audit_runs (workspace_id, project_id, id),
	UNIQUE (workspace_id, project_id, id),
	UNIQUE (job_id),
	CHECK (subjects >= 1 AND expected >= 1)
)

;


CREATE TABLE audit_findings (
	audit_id UUID NOT NULL,
	frontier_id UUID,
	snapshot_id UUID,
	enrichment_item_id UUID,
	fingerprint VARCHAR(64) NOT NULL,
	rule_id VARCHAR(64) NOT NULL,
	rule_version VARCHAR(32) NOT NULL,
	url VARCHAR(8192) NOT NULL,
	result VARCHAR(16) NOT NULL,
	reason VARCHAR(64) NOT NULL,
	severity VARCHAR(16) NOT NULL,
	confidence DOUBLE PRECISION,
	evidence JSONB NOT NULL,
	recommendation VARCHAR(2000) NOT NULL,
	observed_at TIMESTAMP WITH TIME ZONE,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id, audit_id) REFERENCES audit_runs (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, frontier_id) REFERENCES crawl_frontier (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, snapshot_id) REFERENCES page_snapshots (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, enrichment_item_id) REFERENCES crawl_enrichment_items (workspace_id, project_id, id),
	UNIQUE (workspace_id, project_id, id),
	UNIQUE (audit_id, fingerprint),
	CHECK (result IN ('pass','fail','unknown','not_applicable')),
	CHECK (confidence BETWEEN 0 AND 1)
)

;

CREATE INDEX ix_audit_findings_rule_result ON audit_findings (audit_id, rule_id, result);


CREATE TABLE audit_issues (
	audit_id UUID NOT NULL,
	finding_id UUID NOT NULL,
	rule_id VARCHAR(64) NOT NULL,
	rule_version VARCHAR(32) NOT NULL,
	fingerprint VARCHAR(64) NOT NULL,
	severity VARCHAR(16) NOT NULL,
	priority VARCHAR(4) NOT NULL,
	score INTEGER NOT NULL,
	confidence DOUBLE PRECISION NOT NULL,
	affected_count INTEGER NOT NULL,
	components JSONB NOT NULL,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id, audit_id) REFERENCES audit_runs (workspace_id, project_id, id),
	FOREIGN KEY(workspace_id, project_id, finding_id) REFERENCES audit_findings (workspace_id, project_id, id),
	UNIQUE (workspace_id, project_id, id),
	UNIQUE (audit_id, fingerprint),
	CHECK (score BETWEEN 0 AND 100 AND confidence BETWEEN 0 AND 1),
	CHECK (affected_count > 0),
	CHECK (priority IN ('P0','P1','P2','P3'))
)

;

CREATE INDEX ix_audit_issues_priority ON audit_issues (audit_id, severity, priority);
