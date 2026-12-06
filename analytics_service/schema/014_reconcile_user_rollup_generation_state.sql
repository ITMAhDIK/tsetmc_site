-- Reconcile historical max-generation fields before the corrected trigger maintains them incrementally.
UPDATE analytics_user_feature_rollup_state AS state
   SET max_timeline_generation=COALESCE((
         SELECT max(source_timeline_generation)
           FROM analytics_user_feature_contributions
          WHERE user_id=state.user_id
       ),0),
       max_friction_generation=COALESCE((
         SELECT max(source_friction_generation)
           FROM analytics_user_feature_contributions
          WHERE user_id=state.user_id
       ),0);
