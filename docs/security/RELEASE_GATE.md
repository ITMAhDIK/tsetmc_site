# Tloomberg Release Security and Quality Gate

A GitHub Pages release from main is not deployed until all three prerequisites are successful:

1. **Build:** minified dashboard JavaScript/CSS, fonts and local vendor assets; validate source and compiled assets; validate static pages, database schemas and dashboard navigation.
2. **Quality:** the full Python test suite, including PostgreSQL integration tests, migrations, microservice contracts and the portfolio/release-gate regression tests.
3. **Security:** full-history Gitleaks scan, dependency vulnerability audit, high-confidence Bandit scan, shell syntax checks, Python compilation, non-root container builds/runtime import checks, production Compose validation, PostgreSQL backup/isolated-restore drill, Trivy scans and CycloneDX SBOM generation.

## Container vulnerability policy

- **All Critical vulnerabilities block deployment**, whether or not an upstream fix is available.
- **High vulnerabilities with an available fix block deployment.**
- **High vulnerabilities without an upstream fix remain visible** in the full Trivy JSON reports and summary artifact. They do not block the release until a vendor fix is published; the artifact must be reviewed and the base image or package re-scanned on subsequent runs.
- The workflow does not suppress findings from the downloadable full reports. The blocking checks are separate from report generation so that the accepted unfixed-High policy is visible and reviewable.
- All 12 runtime images are scanned: SaaS API, Identity, Commerce, Market API, Market Data, Ownership, Portfolio, Screener, CRM, Notification, User Workspace and SaaS Edge.

## Secret scanning

Gitleaks scans the fetched Git history (full depth, all branches and tags). Allowlist exceptions are restricted to synthetic values in named test fixtures and a CI-only placeholder; the default Gitleaks rules remain enabled. The scan report is redacted before it is retained.

## Retained evidence

The security workflow uploads redacted Gitleaks output, per-image Trivy JSON reports, CycloneDX SBOMs and a Markdown summary as GitHub Actions artifacts for 30 days. Dependency audit, static-analysis and backup/restore checks remain independent jobs; any failure blocks the Pages deployment.

## Scope

This gate controls GitHub Pages publication from main. It does not deploy the backend containers or change production database state. Backend runtime deployment remains a separate operational release.
