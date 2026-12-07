CREATE TABLE users (
	id UUID NOT NULL,
	issuer VARCHAR(512) NOT NULL,
	oidc_sub VARCHAR(256) NOT NULL,
	status VARCHAR(16) DEFAULT 'active' NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (issuer, oidc_sub),
	CHECK (status IN ('active','disabled'))
);

CREATE TABLE workspaces (
	id UUID NOT NULL,
	owner_id UUID NOT NULL,
	name VARCHAR(120) NOT NULL,
	timezone VARCHAR(64) NOT NULL,
	status VARCHAR(16) DEFAULT 'active' NOT NULL,
	monthly_budget_usd NUMERIC(18, 6) DEFAULT '0' NOT NULL,
	version INTEGER DEFAULT '1' NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CHECK (monthly_budget_usd >= 0),
	CHECK (status IN ('active','disabled')),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);

CREATE TABLE memberships (
	workspace_id UUID NOT NULL,
	user_id UUID NOT NULL,
	role VARCHAR(16) NOT NULL,
	status VARCHAR(16) DEFAULT 'active' NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (workspace_id, user_id),
	CHECK (role IN ('owner','editor','approver','viewer')),
	CHECK (status IN ('active','disabled')),
	FOREIGN KEY(workspace_id) REFERENCES workspaces (id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE TABLE projects (
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	name VARCHAR(120) NOT NULL,
	primary_url VARCHAR(2048) NOT NULL,
	timezone VARCHAR(64) NOT NULL,
	default_locale VARCHAR(32) NOT NULL,
	status VARCHAR(16) DEFAULT 'active' NOT NULL,
	monthly_budget_usd NUMERIC(18, 6) DEFAULT '0' NOT NULL,
	deleted_at TIMESTAMP WITH TIME ZONE,
	version INTEGER DEFAULT '1' NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (workspace_id, id),
	CHECK (monthly_budget_usd >= 0),
	CHECK (status IN ('active','disabled')),
	FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
);

CREATE TABLE project_members (
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	user_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (workspace_id, project_id, user_id),
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id),
	FOREIGN KEY(workspace_id, user_id) REFERENCES memberships (workspace_id, user_id)
);

CREATE TABLE project_domains (
	hostname VARCHAR(253) NOT NULL,
	scope VARCHAR(16) NOT NULL,
	verified_at TIMESTAMP WITH TIME ZONE,
	verification_token VARCHAR(64) NOT NULL,
	verification_attempted_at TIMESTAMP WITH TIME ZONE,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id),
	UNIQUE (project_id, hostname),
	CHECK (scope IN ('owned','competitor'))
);

CREATE TABLE markets (
	engine VARCHAR(16) NOT NULL,
	country VARCHAR(2) NOT NULL,
	location_code VARCHAR(120) NOT NULL,
	language VARCHAR(32) NOT NULL,
	device VARCHAR(16) NOT NULL,
	enabled BOOLEAN DEFAULT 'true' NOT NULL,
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id),
	UNIQUE (project_id, engine, country, location_code, language, device),
	CHECK (engine IN ('google','yandex')),
	CHECK (device IN ('desktop','mobile'))
);

CREATE TABLE audit_events (
	id UUID NOT NULL,
	workspace_id UUID NOT NULL,
	project_id UUID,
	actor_id UUID NOT NULL,
	action VARCHAR(64) NOT NULL,
	resource_id UUID NOT NULL,
	request_id UUID NOT NULL,
	occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(workspace_id, project_id) REFERENCES projects (workspace_id, id),
	FOREIGN KEY(workspace_id) REFERENCES workspaces (id),
	FOREIGN KEY(actor_id) REFERENCES users (id)
);
