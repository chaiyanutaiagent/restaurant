# Central public web overlay — 2026-12-01

This is a scoped release input, not a replacement for the repository's dirty
frontend or the existing SPA. It changes only central-host marketing routing and
signup plan selection. Expense work is excluded.

The immutable base image is
`sha256:6ec0d5c0ebba5f79c46132bbb490f1328a38dcda3b478047980d2d677560ce9f`,
from the 2026-11-30 public frontend deployment. The package-platform assembly's
frontend source hashes are in `baseline-source-manifest.json`; its signup source
must match `8dff2b0bef6a800bf36652a71d9bb5a1f47f8c230fc147931cfeaa8bf4b4ea00`
before applying `signup-plan-query.patch`. Resulting source is
`0f77d3ced25b4853037c0b416d65b2c197730e777bce4f280fb78469524eb03b`.
This commit intentionally does not absorb unrelated, pre-existing changes from
that assembly into canonical application files. Reproducing the SPA build needs
that exact source assembly and its existing installed dependencies, in addition
to this overlay. The baseline image alone contains compiled assets, not TS source.

Preparation performed in a separate candidate:

1. Verify assembly hashes and apply only the signup patch.
2. Run `npm run type-check` and `npm run build` once for this changed candidate.
3. Run `python3 compose-overlay.py <new-dist> <new-overlay>`.
4. Run `python3 check-wiring.py <new-overlay> <new-evidence>` once for new routing.

Completed results are recorded here. Do not rerun completed checks merely to
regenerate results. Marketing adapter's ten focused groups and header delta are
reused separately; no old signup, POS, financial or full suite is run.

`compose-overlay.py` retains old precache assets, preserves the live worker
algorithm, private API cleanup, NetworkOnly rules and existing navigation
exclusions. Only the central host excludes exact `/` (including query) from SPA
fallback. Nginx serves the marketing document only at that central root; normal
SPA index, company roots, signup and platform paths are retained. Marketing
assets have a unique namespace. All public files are mode 0644.

Server `release.py prepare` verifies the pinned baseline, takes private image,
HTML/config and platform database backups, and builds an immutable overlay image
without network. `deploy` uses the existing tested Docker replacement lifecycle,
holds on recent/active frontend traffic, keeps the original container stopped
for rollback and checks protected containers/data fingerprints. It never changes
gateway, DNS, backend, accounts, grants, schema or business records. The shared
public frontend container is swapped briefly; zero interruption is not claimed.
Before cutover, the CTO reviews the backup and image manifest. Private backups
and container/environment inspection stay only on the deployment host, not Git.

Residual limit: IAB transport is unavailable, so the changed rendered page has
not been visually checked. No real signup, email, payment or tax submission is
performed. UAT is not deployed. Marketing links use the existing live signup and
login; no fake password collection or simulated success is served.
