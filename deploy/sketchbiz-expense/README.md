# Sketchbiz expense release — 2026-12-01

Approved scope: existing Intake expense → existing AP/payment/WHT/VAT and posted
profit. No replacement ledger, payroll/tax engine, bank integration, real expense
or payment. No The Loft or APK changes. Public web release 4242bf3 is separate.

This commit contains exact live-baseline patches and new task files. It does not
absorb the workspace's unrelated dirty files. Runtime base is 4b70455459fb and
owner base is 2a8ee9a72ac8 from the retained November 30 AP release. Full hashes
are in source-manifest.json; retained source assemblies are identified by the
backend/frontend baseline manifests. `compose.py` reproduces scoped inputs from
those assemblies. The frontend TS baseline is a retained source assembly, not
recoverable from compiled image alone; it must match the recorded hashes before
building. No source, private fixture, credentials or backup is fetched implicitly.

Validation is in validation.json: original passed evidence reused only where
applicable; new target migration/configuration, ordinary-auth middleware/route and
native request-key composition checks passed in an internal synthetic database.
Fixture setup stops and the post-assertion cleanup error are retained separately.
Only previously unreached checks continued; old groups/builds were not replayed.
Changed frame/cache/pending-source UI uses focused function/static proof. CTO's
IAB proof covers unchanged form/detail paths, not a new target visual check.

Approved configuration A changes exactly six existing branch-exclusive roles:
checker records, owner reviews/posts/links/pays. Existing maker/checker separation
remains; role service invalidates normal sessions, so normal login is required
after activation. Three Intake catalog codes are registered without granting
other companies. Account 2103 is liability/credit, zero opening balance, created
through AccountingService and audited. No user, assignment, wildcard or DMK grant.

The dedicated ERP migration is sbexpense0035 after recipeops0034. The release
caller verifies physical system 7700809504367194146, database, role and sole
Sketchbiz company on the same transaction that executes the reviewed helpers and
Alembic stamp. App role owns/uses the additive tables. No historical backfill.

`release.py prepare` verifies source/image baselines and makes private rollback
images, app/html/config archives and both operational/identity DB dumps, then
immutable overlay images. Only `INTAKE_ENABLED=true` is added to runtime config;
the tested existing lifecycle core is retained with a bounded expected-config
override for that single flag. CTO reviews receipts before `deploy`. There are
no customer financial API calls. Stage metadata, activity, health and protected
data/Loft/105/SW/source hashes gate actual replacement.

Rollback restores code/container/config. Additive schema, approved grants/account
and immutable audits remain; no destructive downgrade or dump restore over new
business data. Tax Center is read-only in the three dedicated scopes: no sync,
close/reconcile/export or tax filing is enabled. WHT remains accountant-reviewed;
there is no employee payroll calculation. Profit includes posted branch GL only,
not drafts or unallocated shared expenses. UAT is not deployed by this release.
