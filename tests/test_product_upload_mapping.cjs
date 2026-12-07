// Navigation lifecycle tests using a read-only status endpoint.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const elements = new Map();
const calls = [];
const popups = [];
const el = id => {
  if (!elements.has(id)) elements.set(id, {});
  return elements.get(id);
};
const available = {
  url: '/?page=edition_ops&edition_upload=1&edition_product=gid%3A%2F%2Fshopify%2FProduct%2F123',
  state: 'Available in Edition Ops',
  reason: 'Use Add / Attach PSD in Edition Ops.',
};
const pending = {
  url: '/?page=edition_ops&edition_search=Tempted',
  state: 'Pending / not found in Edition Ops',
  reason: 'No PSD was attached.',
};
let respond = async () => ({mapping: available});
let blocked = false;
const context = {
  URL,
  document: {getElementById: el},
  location: {origin: 'http://fixture'},
  open(url, target, features) {
    assert.equal(url, 'about:blank');
    assert.equal(target, '_blank');
    assert.match(features, /^popup,/);
    if (blocked) return null;
    const popup = {
      document: {body: {}},
      location: {replace(url) {popup.url = url;}},
      close() {popup.closed = true;},
    };
    popups.push(popup);
    return popup;
  },
};
context.window = context;
vm.runInNewContext(fs.readFileSync('components/product_uploads/mapping.js', 'utf8'), context);
const panel = context.ProductUploadMapping({
  request: (...args) => {
    calls.push(args);
    return respond();
  },
});

(async () => {
  panel.sync({id: 'one'}, true);
  assert.equal(calls.length, 0);
  assert.equal(el('map').textContent, 'Mapping');

  let resolve;
  respond = () => new Promise(callback => {resolve = callback;});
  const lookup = el('map').onclick();
  assert.equal(popups.length, 1, 'click must open the popup before the response');
  assert.equal(popups[0].document.body.textContent, 'Checking Edition Ops…');
  assert.deepEqual(calls, [['mapping-status?id=one']]);
  resolve({mapping: available});
  await lookup;
  assert.equal(popups[0].url, 'http://fixture' + available.url);
  assert.equal(el('mapping-status').textContent, available.state);

  respond = async () => ({mapping: pending});
  await el('mapping-refresh').onclick();
  assert.equal(el('mapping-status').textContent, pending.state);
  assert.equal(popups.length, 1, 'refresh checks status without opening a popup');
  await el('map').onclick();
  assert.equal(popups[1].url, 'http://fixture' + pending.url);

  respond = () => new Promise(callback => {resolve = callback;});
  const stale = el('map').onclick();
  panel.sync({id: 'two'}, true);
  resolve({mapping: available});
  await stale;
  assert.equal(popups[2].url, undefined);
  assert.equal(popups[2].closed, true);

  respond = async () => {throw Error('offline');};
  await el('map').onclick();
  assert.equal(el('mapping-status').textContent, 'Status unavailable');
  assert.equal(popups[3].closed, true);

  blocked = true;
  respond = async () => ({mapping: available});
  await el('map').onclick();
  assert.equal(el('mapping-status').textContent, available.state);
  assert.match(el('mapping-reason').textContent, /Allow popups/);
  panel.dispose();
  assert.equal(el('map').disabled, true);
  console.log('Mapping popup checks passed');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
