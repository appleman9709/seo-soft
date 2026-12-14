-- Immutable T09 task DDL snapshot.


CREATE TABLE seo_tasks (
	issue_id UUID NOT NULL,
	title VARCHAR(200) NOT NULL,
	status VARCHAR(16) DEFAULT 'open' NOT NULL,
	priority VARCHAR(4) NOT NULL,
	assignee_id UUID,
	created_by UUID NOT NULL,
	version INTEGER DEFAULT '1' NOT NULL,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id, issue_id) REFERENCES audit_issues (workspace_id, project_id, id),
	UNIQUE (workspace_id, project_id, id),
	UNIQUE (project_id, issue_id),
	CHECK (status IN ('open','in_progress','done')),
	CHECK (priority IN ('P0','P1','P2','P3')),
	CHECK (version > 0),
	FOREIGN KEY(assignee_id) REFERENCES users (id),
	FOREIGN KEY(created_by) REFERENCES users (id)
)

;

CREATE INDEX ix_seo_tasks_project_status ON seo_tasks (project_id, status);


CREATE TABLE task_comments (
	task_id UUID NOT NULL,
	author_id UUID NOT NULL,
	idempotency_key UUID NOT NULL,
	body VARCHAR(4000) NOT NULL,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id, task_id) REFERENCES seo_tasks (workspace_id, project_id, id),
	UNIQUE (workspace_id, project_id, id),
	UNIQUE (project_id, idempotency_key),
	CHECK (length(body) BETWEEN 1 AND 4000),
	FOREIGN KEY(author_id) REFERENCES users (id)
)

;

CREATE INDEX ix_task_comments_task ON task_comments (task_id, id);
