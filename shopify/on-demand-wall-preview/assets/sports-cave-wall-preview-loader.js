(function () {
  'use strict';
  if (window.__scLightPreviewLoader) return;
  window.__scLightPreviewLoader = true;
  const assets = new Map();
  const pendingRoots = new WeakMap();
  let active = null;

  function loadAsset(url, stylesheet) {
    if (!url) return Promise.reject(new Error('Missing preview asset'));
    if (!assets.has(url)) {
      const pending = new Promise(function (resolve, reject) {
        const node = document.createElement(stylesheet ? 'link' : 'script');
        const timer = setTimeout(function () { fail(); }, 20000);
        function fail() {
          clearTimeout(timer);
          node.remove();
          reject(new Error('Preview asset unavailable'));
        }
        if (stylesheet) { node.rel = 'stylesheet'; node.href = url; }
        else { node.src = url; }
        node.onload = function () { clearTimeout(timer); resolve(); };
        node.onerror = fail;
        document.head.append(node);
      }).catch(function (error) { assets.delete(url); throw error; });
      assets.set(url, pending);
    }
    return assets.get(url);
  }

  async function hydrate(root) {
    if (root.querySelector('[data-sc-wall-overlay]')) return;
    const url = new URL(location.href);
    url.searchParams.delete('sections');
    url.searchParams.set('section_id', 'sc-wall-preview');
    const controller = new AbortController();
    const timer = setTimeout(function () { controller.abort(); }, 20000);
    try {
      const response = await fetch(url, { signal: controller.signal });
      if (!response.ok) throw new Error('Preview unavailable');
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      const content = doc.querySelector('[data-sc-wall-root]');
      if (!content?.querySelector('[data-sc-wall-overlay]') || content.dataset.productId !== root.dataset.productId) throw new Error('Preview unavailable');
      for (const attr of content.attributes) root.setAttribute(attr.name, attr.value);
      root.replaceChildren(...Array.from(content.childNodes));
    } finally { clearTimeout(timer); }
  }

  function prepare(root) {
    if (root.scWallOpen) return Promise.resolve();
    if (!pendingRoots.has(root)) {
      const work = Promise.allSettled([
        hydrate(root),
        loadAsset(root.dataset.scWallCss, true),
        loadAsset(root.dataset.scWallArtwork, false)
      ]).then(function (results) {
        const failure = results.find(function (result) { return result.status === 'rejected'; });
        if (failure) throw failure.reason;
        return loadAsset(root.dataset.scWallJs, false);
      }).then(function () {
        document.dispatchEvent(new CustomEvent('sc:wall-preview:hydrate', { detail: { root: root } }));
        if (typeof root.scWallOpen !== 'function') throw new Error('Preview unavailable');
      }).finally(function () { pendingRoots.delete(root); });
      pendingRoots.set(root, work);
    }
    return pendingRoots.get(root);
  }

  function openPhotoChooser(trigger, root) {
    const dialog = document.createElement('dialog');
    dialog.setAttribute('aria-label', 'Take a photo of your wall');
    dialog.setAttribute('data-sc-wall-chooser', '');
    dialog.innerHTML = `
      <style>
        [data-sc-wall-chooser] {
          position: fixed; inset: 0; margin: auto; box-sizing: border-box;
          width: clamp(480px,50vw,900px); max-width: calc(100vw - 32px);
          padding: 42px 12px 14px; overflow: clip; text-align: center;
          background: #0b0b0d; color: #f5f2ea; border: 1px solid #d4a54c66;
          border-radius: 12px; box-shadow: 0 14px 48px #0004; font: inherit;
        }
        [data-sc-wall-chooser]::backdrop { background: #0004; }
        [data-sc-wall-chooser] [hidden] { display: none !important; }
        [data-sc-wall-chooser] h2 { font: inherit; font-size: clamp(18px,2vw,24px); margin: 0 0 10px; color: inherit; }
        [data-sc-wall-chooser] p { margin: 8px 0 0; font-size: 13px; }
        [data-sc-wall-chooser] button {
          min-height: 44px; padding: 11px 18px; border: 1px solid #d4a54c66; border-radius: 5px;
          background: #161619; color: inherit; font: inherit; font-size: 13px; font-weight: 650; cursor: pointer;
        }
        [data-sc-wall-chooser] [data-chooser-camera] { background: #d4a54c; border-color: #d4a54c; color: #0b0b0d; }
        [data-sc-wall-chooser] [data-chooser-close] {
          position: absolute; top: 8px; right: 10px; display: grid; place-items: center;
          width: 34px; height: 34px; min-height: 34px; padding: 0; background: transparent; border-color: #ffffff14;
        }
        [data-sc-wall-chooser] button:focus-visible { outline: 2px solid #d4a54c; outline-offset: 3px; }
        [data-sc-wall-chooser] button:disabled { opacity: .6; }
        [data-sc-wall-chooser] .sc-wall-chooser-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; }
        @media (max-width: 600px) {
          [data-sc-wall-chooser] { width: 100%; max-width: calc(100vw - 20px); }
        }
      </style>
      <button type="button" data-chooser-close aria-label="Close preview">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
      </button>
      <h2>Take a photo of your wall</h2>
      <div class="sc-wall-chooser-actions">
        <button type="button" data-chooser-camera>Take photo</button>
        <button type="button" data-chooser-upload>Upload</button>
      </div>
      <input type="file" accept="image/*" hidden>
      <p role="status" hidden></p>
      <button type="button" data-chooser-retry hidden>Try again</button>`;
    const close = dialog.querySelector('[data-chooser-close]');
    const camera = dialog.querySelector('[data-chooser-camera]');
    const upload = dialog.querySelector('[data-chooser-upload]');
    const input = dialog.querySelector('input');
    const status = dialog.querySelector('[role="status"]');
    const retry = dialog.querySelector('[data-chooser-retry]');
    const session = { dialog: dialog };
    const htmlOverflow = document.documentElement.style.overflow;
    const bodyOverflow = document.body.style.overflow;
    let selection = null;
    let choosingFile = false;
    active = session;
    document.body.append(dialog);
    document.documentElement.style.overflow = 'hidden';
    document.body.style.overflow = 'hidden';
    trigger.setAttribute('aria-expanded', 'true');

    function dismiss() {
      if (active !== session) return;
      active = null;
      dialog.close();
      dialog.remove();
      document.documentElement.style.overflow = htmlOverflow;
      document.body.style.overflow = bodyOverflow;
      if (trigger.isConnected) {
        trigger.setAttribute('aria-expanded', 'false');
        trigger.focus({ preventScroll: true });
      }
    }
    function openSelection() {
      if (active !== session || choosingFile || !root.isConnected || !root.scWallOpen) return;
      dismiss();
      root.scWallOpen(selection);
    }
    async function attempt() {
      retry.hidden = true;
      status.hidden = true;
      try {
        await prepare(root);
        openSelection();
      } catch (error) {
        if (active !== session) return;
        status.textContent = root.dataset.scWallError || 'Your wall preview could not load. Please try again.';
        status.hidden = false;
        retry.hidden = false;
        trigger.dispatchEvent(new CustomEvent('sc:wall-preview-error', { bubbles: true }));
      }
    }
    function select(value) {
      selection = value;
      camera.disabled = true;
      upload.disabled = true;
      if (root.scWallOpen) openSelection();
    }
    close.addEventListener('click', dismiss);
    dialog.addEventListener('cancel', function (event) { event.preventDefault(); dismiss(); });
    dialog.addEventListener('click', function (event) {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dismiss();
    });
    camera.addEventListener('click', function () { select({ camera: true }); });
    upload.addEventListener('click', function () {
      choosingFile = true;
      input.value = '';
      input.click();
    });
    input.addEventListener('change', function () {
      choosingFile = false;
      if (input.files[0]) select({ file: input.files[0] });
      else openSelection();
    });
    input.addEventListener('cancel', function () { choosingFile = false; openSelection(); });
    retry.addEventListener('click', attempt);
    dialog.showModal();
    close.focus({ preventScroll: true });
    attempt();
  }

  let stopEmailWatch = function () {};

  function openPreview(trigger) {
    if (!trigger || trigger.disabled || trigger.getAttribute('aria-disabled') === 'true') return false;
    const root = document.querySelector('.section-main-product [data-sc-wall-root]') || document.querySelector('[data-sc-wall-root]');
    if (!root) return false;
    stopEmailWatch();
    if (active) { active.dialog.querySelector('button:not([hidden])')?.focus(); return true; }
    trigger.focus({ preventScroll: true });
    if (root.scWallOpen) root.scWallOpen();
    else openPhotoChooser(trigger, root);
    return true;
  }

  document.addEventListener('click', function (event) {
    const target = event.target instanceof Element ? event.target : event.target.parentElement;
    const trigger = target?.closest('[data-sc-wall-preview-trigger]');
    if (!trigger || trigger.disabled || trigger.getAttribute('aria-disabled') === 'true') return;
    event.preventDefault();
    openPreview(trigger);
  });

  function watchEmailPreview() {
    if (new URL(location.href).searchParams.get('sc_wall_preview') !== '1') return;
    let finished = false;
    const observer = new MutationObserver(tryOpen);
    const deadline = setTimeout(stop, 20000);
    function stop() {
      finished = true;
      observer.disconnect();
      clearTimeout(deadline);
      document.removeEventListener('shopify:section:load', tryOpen);
    }
    function tryOpen() {
      if (finished) return;
      const trigger = document.querySelector('.section-main-product [data-sc-wall-preview-trigger]') || document.querySelector('[data-sc-wall-preview-trigger]');
      try {
        if (!openPreview(trigger)) return;
        const url = new URL(location.href);
        url.searchParams.delete('sc_wall_preview');
        history.replaceState(history.state, '', url);
      } catch (error) {
        stop();
      }
    }
    stopEmailWatch = stop;
    observer.observe(document.documentElement, {
      childList: true, subtree: true, attributes: true,
      attributeFilter: ['disabled', 'aria-disabled', 'data-sc-wall-root', 'data-sc-wall-preview-trigger']
    });
    document.addEventListener('shopify:section:load', tryOpen);
    tryOpen();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', watchEmailPreview, { once: true });
  else watchEmailPreview();
}());
