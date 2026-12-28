const main = document.querySelector('[data-page]');
const get = (id) => document.getElementById(id);
const status = (message) => { get('status').textContent = message; };
const prefix = '/api/webacc/v1';
const loopback = location.hostname === '127.0.0.1';
let customer;
let challenge;
let changingEmail = false;
let privacyVersion;
const challengeFields = new Map();
const challengeActions = {
  auth_start: 'request a sign-in code',
  auth_recover: 'recover your account',
  email_change: 'change your email address',
};

async function api(path, method = 'GET', payload) {
  const headers = {};
  if (payload !== undefined) headers['Content-Type'] = 'application/json';
  if (customer && method !== 'GET') headers['X-CSRF-Token'] = customer.csrf;
  const response = await fetch(prefix + path, {
    method, headers, body: payload === undefined ? undefined : JSON.stringify(payload),
    credentials: 'same-origin', redirect: 'error', cache: 'no-store',
  });
  if (!response.ok) {
    const error = new Error(String(response.status));
    const detail = await response.json().catch(() => null);
    error.code = detail?.error;
    throw error;
  }
  if (response.status === 204) return undefined;
  return response.json();
}

function show(id, visible) {
  const element = get(id);
  if (element) element.hidden = !visible;
}

function operation(target, action) {
  return async (event) => {
    event.preventDefault();
    const controls = target.matches('form') ? [...target.querySelectorAll('button')] : [target];
    if (controls.some((button) => button.disabled)) return;
    controls.forEach((button) => { button.disabled = true; });
    status('Working…');
    try {
      await action(event);
    } catch (error) {
      const messages = {
        400: 'That verification code or invitation is unavailable. Check the value and try again.',
        401: 'Your session has expired. Reload the page to sign in.',
        403: 'This action is unavailable for your account.',
        404: 'The requested fixture or compatible release is unavailable.',
        422: 'Use a synthetic .test email address and check the form fields.',
        429: 'Too many attempts. Try again later.',
      };
      const challengeErrors = {
        challenge_required: 'Complete a new local verification check and try again.',
        challenge_invalid: 'The local verification check expired or was already used. Complete a new check.',
        challenge_unavailable: 'The local verification check is unavailable. Try again.',
      };
      status(challengeErrors[error.code] || messages[error.message] || 'The local service is unavailable. Try again.');
    } finally {
      controls.forEach((button) => { button.disabled = false; });
    }
  };
}

function bind(id, event, action) {
  const target = get(id);
  if (target) target.addEventListener(event, operation(target, action));
}

function textElement(tag, value) {
  const element = document.createElement(tag);
  element.textContent = value;
  return element;
}

function addFixtureChallenge(form) {
  if (!form) return;
  const field = document.createElement('fieldset');
  const explanation = textElement('p', '');
  const button = textElement('button', 'Complete local verification check');
  button.type = 'button';
  explanation.id = `${form.id}-challenge-status`;
  explanation.setAttribute('role', 'status');
  button.setAttribute('aria-describedby', explanation.id);
  field.hidden = true;
  field.append(textElement('legend', 'Local verification check'), explanation, button);
  form.insertBefore(field, form.querySelector('button'));
  const state = { field, explanation, button, action: undefined, token: undefined };
  challengeFields.set(form, state);
  button.addEventListener('click', operation(button, async () => {
    state.token = undefined;
    explanation.textContent = 'Preparing a synthetic verification check…';
    try {
      const result = await api('/fixture/turnstile', 'POST', { action: state.action });
      state.token = result.token;
      explanation.textContent = 'Local check complete. Submit the account form again.';
    } catch (error) {
      explanation.textContent = 'The local check could not complete. Use the same button to retry.';
      throw error;
    }
  }));
}

async function requestPasswordless(form, endpoint, action, email) {
  const state = challengeFields.get(form);
  if (!state) return api(endpoint, 'POST', { email });
  if (!state.token || state.action !== action) {
    state.action = action;
    state.token = undefined;
    state.field.hidden = false;
    state.explanation.textContent = `Complete the local verification check to ${challengeActions[action]}.`;
    status('Local verification is required.');
    requestAnimationFrame(() => state.button.focus());
    return null;
  }
  const token = state.token;
  state.token = undefined;
  try {
    const response = await api(endpoint, 'POST', { email, turnstile_token: token });
    state.field.hidden = true;
    return response;
  } catch (error) {
    state.explanation.textContent = 'Complete a new check to retry.';
    requestAnimationFrame(() => state.button.focus());
    throw error;
  }
}

function renderDevices() {
  const devices = get('devices');
  if (!devices) return;
  const active = customer.devices.filter((device) => device.revoked_at == null);
  devices.replaceChildren(...active.map((device) => {
    const row = textElement('li', `${device.platform} · app ${device.version} `);
    const button = textElement('button', 'Revoke device');
    button.type = 'button';
    button.addEventListener('click', operation(button, async () => {
      if (!confirm('Revoke this device’s account access?')) {
        status('Device was kept.');
        return;
      }
      await api('/me/devices/' + encodeURIComponent(device.id), 'DELETE');
      await render('Device access revoked.');
    }));
    row.append(button);
    return row;
  }));
  if (active.length === 0) devices.append(textElement('li', 'No active devices.'));
}

async function renderPrivacyRequests() {
  const list = get('privacy-requests');
  if (!list) return;
  const requests = await api('/me/privacy');
  list.replaceChildren(...requests.map((request) => {
    const row = textElement('li', `${request.kind === 'export' ? 'Export' : 'Deletion'} · ${request.status}`);
    if (request.kind === 'export' && request.status === 'approved') {
      const link = textElement('a', 'Download approved export');
      link.href = prefix + '/me/privacy/' + encodeURIComponent(request.id) + '/export';
      row.append(' · ', link);
    }
    return row;
  }));
  if (!requests.length) list.append(textElement('li', 'No data requests.'));
}

async function render(message = '') {
  try {
    customer = await api('/me');
  } catch (error) {
    if (error.message !== '401') throw error;
    customer = undefined;
  }
  show('email', !customer);
  show('code', false);
  show('customer', Boolean(customer));
  show('platform', customer?.access_status === 'active');
  if (customer) {
    if (get('identity')) get('identity').textContent = `${customer.email} · email verified · ${customer.edition || 'No entitlement'}`;
    if (get('beta-state')) get('beta-state').textContent = ({
      pending: 'Your beta application is pending review.',
      approved: 'Your beta application was approved.',
      rejected: 'Your beta application was declined.',
    })[customer.beta_status] || 'You have not applied for beta access.';
    if (get('preferences')) get('preferences').elements.analytics.checked = customer.optional_analytics;
    show('apply', !customer.beta_status);
    renderDevices();
    await renderPrivacyRequests();
    if (get('newsletter')) {
      const preference = await api('/me/newsletter');
      get('newsletter').elements.subscribed.checked = preference.status === 'subscribed';
      get('newsletter').elements.locale.value = preference.locale;
    }
  }
  status(message || (main.dataset.page === 'downloads' && customer?.access_status !== 'active'
    ? 'An approved account with download access is required.' : 'Local fixture preview. Use synthetic data only.'));
}

if (!loopback) {
  status('Account actions are unavailable here. Visit Early Access for the support email link.');
} else {
  api('/status').then(async (result) => {
    if (result.mode !== 'fixture') throw new Error('Fixture service is unavailable');
    privacyVersion = result.privacy_version;
    if (result.turnstile === 'fixture') {
      addFixtureChallenge(get('email'));
      addFixtureChallenge(get('change-email'));
    }
    if (main.dataset.page === 'unsubscribe') {
      show('unsubscribe', true);
      status('Use your local fixture unsubscribe token.');
    } else {
      await render();
    }
  }).catch(() => status('The local account service is unavailable.'));
}

bind('email', 'submit', async (event) => {
  const recover = event.submitter?.value === 'recover';
  const endpoint = recover ? '/auth/recover' : '/auth/start';
  const result = await requestPasswordless(get('email'), endpoint, recover ? 'auth_recover' : 'auth_start', get('address').value);
  if (!result) return;
  changingEmail = false;
  challenge = result.challenge;
  show('email', false);
  show('code', true);
  get('verification').focus();
  status('A verification code is ready in the local fixture mailbox.');
});
bind('change-email', 'submit', async () => {
  const result = await requestPasswordless(get('change-email'), '/me/email/start', 'email_change', get('new-address').value);
  if (!result) return;
  changingEmail = true;
  challenge = result.challenge;
  show('customer', false);
  show('code', true);
  get('verification').focus();
  status('A code for the new address is ready in the local fixture mailbox.');
});
bind('fixture-code', 'click', async () => {
  const result = await api('/fixture/mail', 'POST', { token: challenge });
  get('verification').value = result.code;
  get('verification').focus();
  status('Local fixture code filled in.');
});
bind('restart', 'click', async () => { challenge = undefined; await render(); });
bind('code', 'submit', async () => {
  await api(changingEmail ? '/me/email/verify' : '/auth/verify', 'POST', {
    challenge, code: get('verification').value,
  });
  get('code').reset();
  challenge = undefined;
  await render('Email verified.');
});
bind('logout', 'click', async () => { await api('/me/logout', 'POST'); await render('Signed out.'); });
bind('apply', 'click', async () => { await api('/me/beta', 'POST'); await render(); });
bind('invite', 'submit', async () => {
  await api('/me/invitations', 'POST', { token: get('invitation').value.trim() });
  get('invite').reset();
  await render();
});
bind('preferences', 'submit', async () => {
  await api('/me/consent', 'PUT', {
    privacy_version: privacyVersion, optional_analytics: get('preferences').elements.analytics.checked,
  });
  await render('Preferences saved.');
});
bind('newsletter', 'submit', async () => {
  const form = get('newsletter');
  const preference = await api('/me/newsletter', 'PUT', {
    subscribed: form.elements.subscribed.checked, locale: form.elements.locale.value, consent_version: 1,
  });
  get('newsletter-result').textContent = preference.fixture_unsubscribe_token
    ? `Local unsubscribe token: ${preference.fixture_unsubscribe_token}` : 'Newsletter subscription disabled.';
  status('Newsletter preference saved.');
});
bind('unsubscribe', 'submit', async () => {
  await api('/newsletter/unsubscribe', 'POST', { token: get('unsubscribe-token').value.trim() });
  get('unsubscribe').reset();
  status('If the token was active, the newsletter subscription has been removed.');
});
bind('request-export', 'click', async () => {
  await api('/me/privacy', 'POST', { kind: 'export' });
  await render('Export requested.');
});
bind('request-delete', 'click', async () => {
  if (!confirm('Request permanent deletion of this fixture account?')) {
    status('Deletion request canceled.');
    return;
  }
  await api('/me/privacy', 'POST', { kind: 'delete' });
  await render('Deletion requested. An administrator will review it.');
});
bind('platform', 'submit', async () => {
  const output = get('release');
  output.replaceChildren();
  const query = new URLSearchParams(new FormData(get('platform')));
  const release = await api('/releases/latest?' + query);
  if (!release) { status('No compatible release is available.'); return; }
  output.append(textElement('h2', `OctaScene ${release.version}`));
  output.append(textElement('p', release.notes));
  output.append(textElement('p', `SHA-256: ${release.sha256}`));
  const grant = textElement('button', 'Get fixture download link');
  grant.type = 'button';
  grant.addEventListener('click', operation(grant, async () => {
    const result = await api('/releases/' + encodeURIComponent(release.id) + '/grants', 'POST');
    const url = new URL(result.url, location.origin);
    if (url.origin !== location.origin || !url.pathname.startsWith(prefix + '/downloads/')) throw new Error('Invalid download');
    const link = textElement('a', 'Download synthetic fixture');
    link.href = url.href;
    grant.replaceWith(link);
    link.focus();
    status('A temporary fixture download link is ready.');
  }));
  output.append(grant);
  status('Compatible local fixture release found.');
});
