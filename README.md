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
