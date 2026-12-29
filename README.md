# octascene
AI Production Suite

## Local account preview

Serve this static directory on the same loopback origin as a WEBACC v1 fixture API. The preview detects fixture mode and uses only synthetic .test identities. Static hosting alone leaves account actions unavailable. The public early-access email link remains available. The fixture does not send messages or serve actual installers.

## Static blog and learning build

Install the local Python dependencies from `site_content/requirements.txt`. Build the marketing site and learning center without authentication or a database:

```sh
python site_content/build_site.py --output /tmp/octascene-site --report /tmp/octascene-seo.json
```

The output path must be new. The optional report is written outside the public output. To include reviewed articles, pass `--published /path/to/approved-projection.json`. Only explicit published revisions are accepted. Private source drafts, editorial routes, reports and build scripts are excluded from the output. The empty blog still provides browsing and search. Static files include RSS, sitemap, robots, 404, redirect and cache policies.

Use the public image catalog with meaningful alt text. The build creates 480 px and 960 px WebP derivatives for article and showcase use. Article Markdown renders with raw HTML disabled and links limited to local routes. Use the templates in `site_content/templates.md` for public guides and announcements. Product instructions and release claims should be reviewed against the current OctaScene application documentation before publishing.

### Static launch profiles

The build emits canonical `/blog/` and `/docs/` directories. Existing `/learn/` URLs and `guide.html` redirect to their documentation equivalents. Individual page canonicals are extensionless to match Workers Static Assets. The output keeps the `.html` files used by that resolver.

- `--profile fixture` keeps loopback-only account controls for development. This is the default.
- `--profile marketing` builds the website, blog and documentation without account, download or newsletter controls. Early access uses the existing email link.
- `--profile staging` uses marketing-only pages and excludes every page from indexing. A hosted staging environment also requires its own access controls and isolated services.

`site_content/cloudflare-assets.example.json` is a manual release template, kept outside upload output. It assumes the qualified static directory is named `site/` next to the reviewed configuration. The template does not include a deployment hook, remote endpoint, credential, domain binding or CI workflow.

### Optional website analytics

The standard marketing build ships no analytics loader, provider IDs or consent UI.
The footer and Learning Center use ordinary links to the official OctaScene
YouTube channel. The homepage identifies the same channel in Organization JSON-LD.

After separate approval, copy `site_content/analytics.example.json` outside
the checkout, set `production_enabled` to `true`, and set only the
approved public IDs. An omitted or false activation flag emits no loader. Build with
`--profile marketing --analytics-config /path/to/reviewed.json`.
Use `null` for any disabled provider. Fixture and staging builds reject
this configuration.

Only the canonical HTTPS apex can show website analytics preferences or load
a provider. Main public pages, Learning Center guides and published articles
can carry the consent controls. Account, download, unsubscribe, privacy,
terms, error, and blog search or taxonomy pages do not carry the loader.
Website analytics uses versioned, browser-local affirmative consent that
expires after 180 days. GA4 requires a dedicated web stream with Enhanced Measurement disabled,
basic consent behavior and an explicit decision to begin data collection.
Cloudflare requires manual snippet mode, with automatic injection disabled.
The manual beacon also requires `X-OctaScene-Cloudflare-Analytics: allowed` on
a fresh same-origin HEAD of the current canonical public page. No packaged
file sets that header. The reviewed edge policy must withhold it in the EEA,
UK, Switzerland and any unknown region, and outside the agreed page set.
Verify the live response and consent behavior before either integration is enabled.

### Synthetic account form challenge

The local fixture service can explicitly enable a synthetic Turnstile
exercise. On an eligible form, request a code, complete the local
verification check, then submit the original form again. The control uses
the existing status and keyboard flow and offers the same button after a
failure. Signup and sign-in share the same action. Recovery and signed-in
email changes use separate action scopes. The client asks only the
loopback account service for a mock token. The marketing build excludes
the account client and presents only the early-access email route.

### Offline IndexNow readiness

The standard marketing, fixture and staging output contains no IndexNow
verification file. To create an explicit local configuration outside the
checkout and served directory, run
`python site_content/indexnow.py new-config /path/to/indexnow.json`.
The generated configuration starts disabled. No command submits URLs.

Build the marketing profile with `--indexnow-inventory /path/to/output.json`
to capture the public entry pages, guides and published article
fingerprints. The inventory stays outside the public output. Compare two
approved publication inventories with
`python site_content/indexnow.py plan /path/to/prior.json /path/to/next.json`.
Use the prior confirmed publication as the baseline. A missing prior
publication is a review decision, not a reason to notify every URL.

Only after separate owner approval, a marketing build can emit the key
file using `--indexnow-config /path/to/reviewed.json --approve-indexnow-verification`
and an explicitly enabled config. Review the exact archive diff before
publication. Key-file approval, website deployment, and notifications
are separate owner decisions. Tests exercise bounded retries, deferral and
deduplication through an injected mock. The repository contains no live
IndexNow sender.
