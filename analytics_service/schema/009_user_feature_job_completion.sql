ALTER TABLE analytics_user_feature_jobs
  DROP CONSTRAINT analytics_user_feature_jobs_status_check;
ALTER TABLE analytics_user_feature_jobs
  ADD CONSTRAINT analytics_user_feature_jobs_status_check
  CHECK (status IN ('pending','running','completed','failed','cancelled'));
