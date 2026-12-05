# ADR 0008 — Semantic UI Identifiers

- Status: Accepted
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Current SDK has generic component IDs but no first-class tab/panel/container contract.

## Decision
Use developer-authored stable page/tab/panel/target/scroll-container keys. Never scrape labels, text, selectors or arbitrary DOM.

## Alternatives considered
DOM text/CSS selector capture; rejected for privacy, instability and PII risk.

## Consequences
Requires frontend instrumentation discipline and registry/versioning.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
