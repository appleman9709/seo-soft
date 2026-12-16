ALTER TABLE gsc_grants ADD COLUMN property_id varchar(2048);
GRANT UPDATE(property_id) ON gsc_grants TO seo_optimus_app;
