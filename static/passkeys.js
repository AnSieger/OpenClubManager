'use strict';

(() => {
  const form = document.querySelector('form[data-passkey]');
  if (!form) return;

  const status = document.getElementById('passkey-status');
  if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials) {
    status.textContent = status.dataset.unavailable;
    return;
  }

  function fromBase64URL(value) {
    return Uint8Array.from(atob(value.replace(/-/g, '+').replace(/_/g, '/')), char => char.charCodeAt(0));
  }

  function toBase64URL(buffer) {
    const chars = Array.from(new Uint8Array(buffer), byte => String.fromCharCode(byte));
    return btoa(chars.join('')).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }

  function readOptions(json, registering) {
    if (registering && PublicKeyCredential.parseCreationOptionsFromJSON) {
      return PublicKeyCredential.parseCreationOptionsFromJSON(json);
    }
    if (!registering && PublicKeyCredential.parseRequestOptionsFromJSON) {
      return PublicKeyCredential.parseRequestOptionsFromJSON(json);
    }

    // Older WebAuthn browsers expect buffers for the challenge and credential IDs.
    const options = { ...json, challenge: fromBase64URL(json.challenge) };
    if (registering) options.user = { ...json.user, id: fromBase64URL(json.user.id) };
    for (const field of ['allowCredentials', 'excludeCredentials']) {
      if (json[field]) options[field] = json[field].map(item => ({ ...item, id: fromBase64URL(item.id) }));
    }
    return options;
  }

  function writeCredential(credential) {
    if (credential.toJSON) return credential.toJSON();

    const raw = credential.response;
    const response = { clientDataJSON: toBase64URL(raw.clientDataJSON) };
    if (raw.attestationObject) {
      response.attestationObject = toBase64URL(raw.attestationObject);
      if (raw.getTransports) response.transports = raw.getTransports();
    } else {
      response.authenticatorData = toBase64URL(raw.authenticatorData);
      response.signature = toBase64URL(raw.signature);
      response.userHandle = raw.userHandle ? toBase64URL(raw.userHandle) : null;
    }
    return {
      id: credential.id, rawId: toBase64URL(credential.rawId), type: credential.type,
      response, clientExtensionResults: credential.getClientExtensionResults(),
    };
  }

  const button = form.querySelector('button[type="submit"]');
  form.hidden = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    status.textContent = status.dataset.prompt;
    const csrf = form.elements.csrfmiddlewaretoken.value;
    const headers = { 'X-CSRFToken': csrf, 'Accept': 'application/json' };
    const registering = form.dataset.passkey === 'create';
    try {
      const begin = await fetch(form.action, {
        method: 'POST', credentials: 'same-origin', headers, body: new FormData(form),
      });
      const options = await begin.json();
      if (!begin.ok) {
        status.textContent = options.error || status.dataset.failed;
        return;
      }

      const publicKey = readOptions(options.publicKey, registering);
      const credential = registering
        ? await navigator.credentials.create({ publicKey })
        : await navigator.credentials.get({ publicKey });
      if (!credential) {
        status.textContent = status.dataset.cancelled;
        return;
      }
      const finish = await fetch(form.dataset.finish, {
        method: 'POST', credentials: 'same-origin',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify({ credential: writeCredential(credential) }),
      });
      const result = await finish.json();
      if (!finish.ok || !result.redirect) {
        status.textContent = result.error || status.dataset.failed;
        return;
      }
      const target = new URL(result.redirect, window.location.href);
      if (target.origin === window.location.origin) window.location.assign(target.href);
      else status.textContent = status.dataset.failed;
    } catch (error) {
      const message = {
        AbortError: 'cancelled', NotAllowedError: 'cancelled',
        InvalidStateError: 'duplicate', NotSupportedError: 'unsupported', SecurityError: 'unavailable',
      }[error.name];
      status.textContent = status.dataset[message || 'failed'];
    } finally {
      button.disabled = false;
    }
  });
})();
