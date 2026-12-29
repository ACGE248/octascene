(() => {
  const preferences = document.querySelector(".website-analytics");
  if (!preferences || location.origin !== "https://octascene.com" || window.top !== window.self) return;

  const { route, cloudflare, ga4 } = preferences.dataset;
  if (location.pathname !== route) return;
  const storageKey = "octascene.website-analytics.v1";
  const scope = JSON.stringify([cloudflare, ga4]);
  const consentLifetimeMs = 180 * 24 * 60 * 60 * 1000;
  const status = preferences.querySelector('[role="status"]');
  let started = false;

  function choice() {
    try {
      const value = JSON.parse(localStorage.getItem(storageKey));
      if (value?.scope === scope && value.expires > Date.now()) return value.allowed === true;
    } catch {
      // Storage can be denied by the browser. Leave analytics off.
    }
    return null;
  }

  function loadScript(src) {
    const script = document.createElement("script");
    script.async = true;
    script.src = src;
    script.referrerPolicy = "origin";
    return script;
  }

  function startGoogle() {
    window.dataLayer = window.dataLayer || [];
    function gtag() { window.dataLayer.push(arguments); }
    gtag("consent", "default", {
      analytics_storage: "denied",
      ad_storage: "denied",
      ad_user_data: "denied",
      ad_personalization: "denied",
    });
    gtag("consent", "update", { analytics_storage: "granted" });
    gtag("js", new Date());
    gtag("config", ga4, {
      send_page_view: false,
      allow_google_signals: false,
      allow_ad_personalization_signals: false,
      page_location: location.origin + route,
      page_referrer: "",
      ignore_referrer: true,
    });
    gtag("event", "page_view", { send_to: ga4 });
    document.head.append(loadScript("https://www.googletagmanager.com/gtag/js?id=" + ga4));
  }

  async function startCloudflare() {
    // The beacon reads document.referrer itself. Do not forward other sites or private routes.
    if (document.referrer && document.referrer !== location.origin + "/") return;
    let response;
    try {
      response = await fetch(route, {
        method: "HEAD", mode: "same-origin", redirect: "error", cache: "no-store",
        credentials: "omit", referrerPolicy: "no-referrer",
      });
    } catch {
      return;
    }
    if (response.status !== 200 || response.headers.get("X-OctaScene-Cloudflare-Analytics") !== "allowed"
        || !eligible()) return;
    const beacon = loadScript("https://static.cloudflareinsights.com/beacon.min.js");
    beacon.type = "module";
    beacon.dataset.cfBeacon = JSON.stringify({ token: cloudflare, spa: false });
    document.head.append(beacon);
  }

  function eligible() {
    return location.href === location.origin + route && choice() === true;
  }

  function refresh() {
    const allowed = choice();
    status.textContent = allowed ? "Analytics allowed on eligible public pages."
      : allowed === false ? "Analytics is off." : "Analytics is off unless you allow it.";
    if (started && !allowed) {
      if (ga4) window["ga-disable-" + ga4] = true;
      location.reload();
      return;
    }
    if (started || !eligible()) return;
    started = true;
    if (ga4) startGoogle();
    if (cloudflare) void startCloudflare();
  }

  function save(allowed) {
    try {
      localStorage.setItem(storageKey, JSON.stringify({
        scope, allowed, expires: Date.now() + consentLifetimeMs,
      }));
    } catch {
      status.textContent = "Your browser did not save the preference.";
      return;
    }
    refresh();
  }

  preferences.querySelector("[data-allow]").addEventListener("click", () => save(true));
  preferences.querySelector("[data-decline]").addEventListener("click", () => save(false));
  window.addEventListener("storage", (event) => {
    if (event.key === storageKey || event.key === null) refresh();
  });
  window.addEventListener("pageshow", refresh);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refresh();
  });
  preferences.hidden = false;
  refresh();
})();
