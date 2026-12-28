const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const { test, before, after } = require('node:test');
const { chromium } = require(process.env.OCTASCENE_PLAYWRIGHT_MODULE || 'playwright');

const site = process.env.OCTASCENE_MOCK_MARKETING_SITE;
const apex = 'https://octascene.com';
const analyticsSetting = 'octascene.website-analytics.v1';
const googleHost = 'www.googletagmanager.com';
const cloudflareHost = 'static.cloudflareinsights.com';
let browser;

before(async () => {
  assert.ok(site, 'Point OCTASCENE_MOCK_MARKETING_SITE at an explicitly configured synthetic build');
  // All responses come from the route mock. The closed loopback proxy blocks fallback traffic.
  browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9' } });
});
after(async () => { await browser?.close(); });

async function withMockSite(callback, regionAllowed = false) {
  const context = await browser.newContext({ serviceWorkers: 'block' });
  const SDKs = [];
  const headRequests = [];
  const blocked = [];
  try {
    await context.route('**/*', async (route) => {
      const request = route.request();
      const { hostname, pathname } = new URL(request.url());
      if (hostname === googleHost || hostname === cloudflareHost) {
        SDKs.push(hostname);
        return route.fulfill({ contentType: 'application/javascript', body: '' });
      }
      if (!['octascene.com', 'www.octascene.com', '127.0.0.1', 'staging.octascene.com'].includes(hostname)) {
        blocked.push(request.url());
        return route.abort();
      }
      if (request.method() === 'HEAD') {
        headRequests.push(pathname);
        return route.fulfill({
          status: 200,
          headers: regionAllowed ? { 'x-octascene-cloudflare-analytics': 'allowed' } : {},
        });
      }
      const suffix = pathname.endsWith('/') ? 'index.html' : '';
      const extension = /\.(?:js|html|css|png|webp|jpg|svg|woff2|ico)$/.test(pathname) ? '' : '.html';
      const relative = pathname.slice(1) + suffix + (suffix ? '' : extension);
      try {
        return await route.fulfill({ path: resolve(site, relative) });
      } catch {
        return route.fulfill({ status: 404, path: resolve(site, '404.html') });
      }
    });
    await callback(await context.newPage(), SDKs, headRequests, context);
    assert.deepEqual(blocked, [], 'unexpected external destinations');
  } finally {
    await context.close();
  }
}

function choose(page, button) {
  return page.getByText('Website analytics preferences', { exact: true }).click()
    .then(() => page.getByRole('button', { name: button }).click());
}

test('GA4 waits for explicit consent, reports the canonical page, and stops after withdrawal across tabs', async () => {
  await withMockSite(async (page, SDKs, heads, context) => {
    await page.goto(apex);
    await choose(page, 'Keep analytics off');
    await page.reload();
    assert.deepEqual(SDKs, []);
    assert.deepEqual(heads, []);
    await choose(page, 'Allow analytics');
    await page.waitForFunction(() => window.dataLayer?.some((command) => command[1] === 'page_view'));
    await page.waitForLoadState('networkidle');
    assert.deepEqual(SDKs, [googleHost]);
    assert.deepEqual(heads, ['/']);
    const queue = await page.evaluate(() => window.dataLayer.map((command) => Array.from(command)));
    assert.deepEqual(queue[0], ['consent', 'default', {
      analytics_storage: 'denied', ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied',
    }]);
    assert.deepEqual(queue[1], ['consent', 'update', { analytics_storage: 'granted' }]);
    const config = queue.find(([operation]) => operation === 'config')[2];
    assert.equal(config.send_page_view, false);
    assert.equal(config.page_location, apex + '/');
    assert.equal(config.page_referrer, '');
    assert.equal(config.allow_google_signals, false);
    assert.equal(config.allow_ad_personalization_signals, false);
    assert.equal(queue.filter(([operation]) => operation === 'event').length, 1);
    await page.goto(apex + '/?query=synthetic#sample');
    assert.deepEqual(SDKs, [googleHost]);
    await page.goto(apex);
    const other = await context.newPage();
    await other.goto(apex + '/docs/');
    await other.waitForLoadState('networkidle');
    const requestCount = SDKs.length;
    await Promise.all([
      other.waitForEvent('domcontentloaded'),
      page.waitForEvent('domcontentloaded'),
      choose(page, 'Keep analytics off'),
    ]);
    await other.waitForLoadState('networkidle');
    assert.equal(await other.evaluate(() => !!window.dataLayer), false);
    assert.equal(await page.evaluate((key) => JSON.parse(localStorage.getItem(key)).allowed, analyticsSetting), false);
    assert.equal(SDKs.length, requestCount);
  });
});

test('Cloudflare needs both consent and the per-request regional signal', async () => {
  await withMockSite(async (page, SDKs, heads) => {
    await page.goto(apex);
    assert.deepEqual(SDKs, []);
    assert.deepEqual(heads, []);
    await choose(page, 'Allow analytics');
    await page.waitForLoadState('networkidle');
    assert.deepEqual(heads, ['/']);
    assert.deepEqual(SDKs.sort(), [cloudflareHost, googleHost].sort());
    assert.equal(await page.locator('script[data-cf-beacon]').getAttribute('data-cf-beacon'),
      '{"token":"00000000000000000000000000000000","spa":false}');
  }, true);
});

test('protected paths and alternate environments never load an SDK even with a saved preference', async () => {
  await withMockSite(async (page, SDKs, heads) => {
    await page.goto(apex);
    await choose(page, 'Allow analytics');
    await page.waitForLoadState('networkidle');
    const sdkCount = SDKs.length;
    const headCount = heads.length;
    for (const url of [
      apex + '/account', apex + '/admin', apex + '/api/webacc/v1/admin/browser', apex + '/downloads',
      apex + '/unsubscribe', apex + '/privacy', apex + '/terms', apex + '/blog/search/',
      apex + '/blog/private-draft/', 'https://www.octascene.com/', 'https://staging.octascene.com/',
      'http://127.0.0.1:8787/',
    ]) {
      await page.goto(url);
      assert.equal(await page.getByText('Website analytics preferences', { exact: true }).isVisible(), false, url);
      assert.equal(await page.evaluate(() => !!window.dataLayer), false, url);
    }
    assert.equal(SDKs.length, sdkCount);
    assert.equal(heads.length, headCount);
  });
});
