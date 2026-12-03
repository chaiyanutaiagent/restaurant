# Five scoped readiness fixes — 2026-12-03

This release contains only the nine previously verified source deltas in
`source/`, composed against the recorded deployed baselines in
`proof/source-manifest.json`. It is an overlay release, not a copy of the dirty
project and not an instruction to deploy this worktree as a whole.

Scope: Sketchbiz leave-balance reads, BOM estimate/read presentation, existing
ERP/HR entry links, owner/operator unsupported accounting-write controls, and
the central app signup selector forwarding to the existing package form.
No schema, grants, accounts, balances, business data, APK or Loft changes.
Dead finance links and the public-root navigation symptom are not fixed here.

Verification reused: 4 backend SQL/service groups and 8 changed-file/frontend
groups. No old suite or completed typecheck rerun. Delivery builds are new:
owner/operator/public. The first assembly omitted `distribution` by an overly
broad `dist*` ignore; corrected packaging, unchanged application source. The
three delivery builds then passed. No new IAB visual/authenticated acceptance
is claimed while the previous user authentication handoff is pending.

Runtime/owner base images: fd80357d / 6c4dde72; operator baseline index
cea6e024; public base image c796618f. Existing runtime/operator entry pairing,
owner retirement worker and public worker algorithm/host-routing preserved.
Public SW changes only its precache entries. Original assets remain in the
immutable base images or operator directory.

Deployment uses the existing guarded replacement/rollback lifecycle. Prepare
Sketchbiz backups/images first, then cut over only after artifact and backup
review. Prepare public frontend after the Sketchbiz release so its protected
service fingerprint binds the new dedicated baseline. Public nginx is unchanged.
Both steps retain stopped original containers and backups; no database restore
or migration is part of rollback. New live transactions are not QA prerequisites.

Server-private backups, container configuration and credentials are not in Git.
See release manifests for delivered asset/source hashes; final deployment
receipts remain in the local candidate and server release directories. UAT is
not deployed. Do not infer permission to fix or activate other modules.
