# Protecting the main Branch

The Pages workflow runs the build, full Python/PostgreSQL suite and security workflow for pull requests targeting \`main\`, and for pushes to \`main\`. Deployment itself remains limited to pushes or manual dispatches on \`main\`.

## Required GitHub branch ruleset

Create a repository ruleset for the branch \`main\` with:

- Enforcement status: **Active**
- Target branch: **main**
- Require a pull request before merging: **On**
- Required approvals: **0** (compatible with a single-maintainer repository; increase to 1 when a second reviewer is routinely available)
- Require status checks to pass: **On**
- Require branches to be up to date before merging: **On**
- Block force pushes: **On**
- Restrict deletions: **On**
- Allow bypass: **No bypass**, unless an audited emergency procedure is explicitly adopted.

## Required status checks

Select these exact GitHub Actions check-run names:

1. \`build\`
2. \`Required full Python and PostgreSQL test suite / pytest\`
3. \`Required security, secrets, image and SBOM checks / Full-history and all-branches secret scan\`
4. \`Required security, secrets, image and SBOM checks / Dependency vulnerability audit\`
5. \`Required security, secrets, image and SBOM checks / PostgreSQL backup and isolated restore drill\`
6. \`Required security, secrets, image and SBOM checks / High-severity Python security analysis\`

These contexts were observed as successful check runs on the deployed commit. The \`deploy\` check is deliberately **not** a required PR check because the deployment job does not run for pull requests.

## Activation and verification

GitHub repository rulesets are server-side repository settings; adding a JSON/YAML file to the source tree does not activate them. Activate the ruleset under **Settings → Rules → Rulesets**, then verify it appears in the repository's active ruleset list and test it with a pull request whose required check is intentionally pending or failing.

The connected GitHub integration used for this maintenance session can inspect the ruleset list but does not expose a ruleset/branch-protection write operation. Therefore the repository administrator must perform the one-time activation in GitHub Settings. Do not report branch protection as active until GitHub confirms the ruleset is active.


## Import file

The ready-to-import ruleset is stored at \`docs/security/main-branch-ruleset.json\`.

1. Open the repository's **Settings → Rules → Rulesets**.
2. Open **New ruleset → Import a ruleset**.
3. Select \`main-branch-ruleset.json\` from this repository (download it first, if needed).
4. Review the imported ruleset and click **Create**.
5. Confirm that the new ruleset is **Active** and targets only \`refs/heads/main\`.

GitHub documents the JSON import path and requires an administrator (or a role with repository-rules edit permission) to create repository rulesets. After creation, verify the active ruleset at \`https://github.com/ITMAhDIK/tsetmc_site/rules\`.
