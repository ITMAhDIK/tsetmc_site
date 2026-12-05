"""Versioned, evidence-first taxonomy for UX friction findings."""

TAXONOMY_VERSION = "ux-friction-taxonomy-v1"
DETECTION_ALGORITHM_VERSION = "ux-friction-v1"
POLICY_VERSION = "repeated-click-burst-3-in-2s-v1"

SIGNAL_DEFINITIONS = {
    "repeated_click_burst": {
        "status": "implemented",
        "description": "At least three trusted, explicitly user-initiated clicks on the same registered control within two seconds and one client instance.",
        "required_events": ["click"],
        "required_evidence": [
            "registered target_id", "client_instance_id", "client_sequence",
            "trusted chronology", "no sequence gap in the observation segment",
            "metadata.source=user_action",
        ],
        "classification": "candidate",
        "severity": "low",
        "deduplication": "session + client instance + target + exact evidence event IDs + algorithm/policy version",
        "window_seconds": 2.0,
        "privacy": "semantic target and event references only; no text, DOM, URL, coordinates or payload",
    },
    "dead_click_candidate": {
        "status": "deferred_no_outcome_contract",
        "description": "A click on a control with a documented expected outcome but no correlated outcome inside a reliable observation window.",
        "required_events": ["click", "correlated_outcome"],
        "required_evidence": ["registered expected-outcome contract", "interaction correlation", "complete observation coverage"],
        "classification": "not_emitted", "severity": "not_assigned",
        "deduplication": "not_implemented", "window_seconds": None,
        "privacy": "requires correlation only; no raw payloads",
    },
    "repeated_validation_error": {
        "status": "deferred_missing_producer",
        "description": "Repeated allow-listed validation failures on the same registered form step without successful completion.",
        "required_events": ["form_validation_error", "task_completion"],
        "required_evidence": ["registered form/field code", "allow-listed reason code", "correlation"],
        "classification": "not_emitted", "severity": "not_assigned",
        "deduplication": "not_implemented", "window_seconds": None,
        "privacy": "field values, form contents, typed text, passwords, OTP and payment data prohibited",
    },
    "repeated_failed_search": {
        "status": "deferred_missing_outcome_producer",
        "description": "Repeated searches with an explicit zero-result, error or timeout outcome.",
        "required_events": ["search_submit", "search_outcome"],
        "required_evidence": ["registered search target", "outcome code", "result count", "interaction correlation"],
        "classification": "not_emitted", "severity": "not_assigned",
        "deduplication": "not_implemented", "window_seconds": None,
        "privacy": "search query text is never collected or analyzed",
    },
    "filter_adjustment_without_outcome": {
        "status": "deferred_missing_outcome_producer",
        "description": "Repeated filter applications without a materially changed result state and without successful task completion.",
        "required_events": ["filter_apply", "filter_outcome", "task_completion"],
        "required_evidence": ["registered filter code", "safe categorical state fingerprint", "outcome correlation"],
        "classification": "not_emitted", "severity": "not_assigned",
        "deduplication": "not_implemented", "window_seconds": None,
        "privacy": "free-form filter values and query content are prohibited",
    },
    "loading_delay": {
        "status": "deferred_missing_producer",
        "description": "An explicit timeout or a reliably correlated loading duration exceeding a configured threshold.",
        "required_events": ["loading_start", "loading_complete_or_timeout"],
        "required_evidence": ["registered feature/panel", "correlation ID", "trusted timestamps"],
        "classification": "not_emitted", "severity": "not_assigned",
        "deduplication": "not_implemented", "window_seconds": None,
        "privacy": "no request URLs, request/response bodies or stack traces",
    },
    "navigation_abandonment": {
        "status": "deferred_unapproved_lifecycle",
        "description": "An explicitly started task with no observed completion before a reliably observed task/session boundary.",
        "required_events": ["task_start", "task_completion", "observed_session_end"],
        "required_evidence": ["explicit task contract", "observed end boundary", "complete timeline"],
        "classification": "not_emitted", "severity": "not_assigned",
        "deduplication": "not_implemented", "window_seconds": None,
        "privacy": "no inferred inactivity timeout or fabricated session end",
    },
    "loop_associated_friction": {
        "status": "context_only",
        "description": "A valid Phase 4 confirmed loop temporally containing an independently detected friction signal.",
        "required_events": ["phase4_confirmed_loop", "independent_phase5_signal"],
        "required_evidence": ["valid Phase 4 generation/version/evidence", "same client instance and sequence interval"],
        "classification": "does_not_upgrade_candidate", "severity": "not_assigned",
        "deduplication": "associated loop IDs are evidence references, not separate findings",
        "window_seconds": None,
        "privacy": "Phase 4 output is contextual only and never proves friction by itself",
    },
}

IMPLEMENTED_SIGNAL_CODES = frozenset(
    code for code, definition in SIGNAL_DEFINITIONS.items()
    if definition["status"] == "implemented"
)


def signal_definition(signal_code: str) -> dict:
    try:
        return SIGNAL_DEFINITIONS[signal_code]
    except KeyError as exc:
        raise ValueError("unknown friction signal code") from exc
