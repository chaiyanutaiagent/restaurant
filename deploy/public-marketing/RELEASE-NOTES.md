# Central marketing release boundary

This candidate is local only. It does not change Git state, the original Preview,
running services, service workers, customer data, credentials or registration state.

Serve `dist/marketing/index.html` only for exact `/` on
`app.foodchainservice.com`, and `dist/marketing-assets/` under `/marketing-assets/`.
Do not overwrite the existing SPA `index.html` or its asset directory.
All registration/login links use the fixed central origin. Package links use
`/signup?plan=fcs-free`, `fcs-monthly`, or `fcs-yearly`. The real registration page
still obtains availability, prices, limits and terms from its existing API.

Apply `signup/signup-plan-query.patch` only after matching its baseline hash to
the release source. The query is honored only on `app.foodchainservice.com`;
tenant and localhost behavior remain unchanged. No form submission, auth,
approval, consent, password handling or API behavior is added to the landing.

## Required release wiring (not performed here)

The current worker's navigation fallback can serve the old SPA at `/`. The release
owner must preserve the existing worker/update mechanism and add a navigation
denylist entry matching **only the exact root URL** (including an optional query),
**only when `self.location.hostname === 'app.foodchainservice.com'`**. Preserve
the platform-workspaces/downloads/.well-known exclusions, API NetworkOnly rules,
private-cache cleanup and behavior for all tenant hosts. Do not unregister the
worker, clear storage, delete caches, or apply a root exclusion to all hosts.
Check the release worker transform against its exact baseline and verify the
central and tenant navigation policies independently. This candidate does not
modify a worker or provide an unverified minified-worker rewrite.

## Evidence and limits

Reuse the original Preview's marketing layout/palette/illustration evidence only.
Its mock signup lifecycle evidence is intentionally inapplicable. New checks here
cover static adapter output, assets, fixed links, removal of fake signup, query
selection and its central-host boundary. Browser checks are blocked by the reported
IAB transport outage; no external browser is used. The removed banner, header button
changed from packages to login (same two-child layout), package anchors and shortened
package notes are a visual delta not yet checked.
No registration, email, payment, financial test, full suite or real signup occurs.

Implemented, deployed, activated and verified readiness must be reported separately.
