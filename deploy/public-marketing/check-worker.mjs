import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const [worker, baseline] = process.argv.slice(2);
function policy(path, hostname) {
  const result = { routes: [], imports: [], precache: [] };
  const workbox = {
    clientsClaim() {}, cleanupOutdatedCaches() {},
    precacheAndRoute(entries) { result.precache = entries; },
    createHandlerBoundToURL(url) { return url; },
    NavigationRoute: class { constructor(handler, options) { this.handler = handler; this.denylist = options.denylist; } },
    NetworkOnly: class {},
    registerRoute(...args) { result.routes.push(args); },
  };
  const define = (_deps, callback) => callback(workbox);
  vm.runInNewContext(fs.readFileSync(path, 'utf8'), {
    self: { define, location: { hostname }, skipWaiting() {} }, define,
    importScripts(...args) { result.imports.push(...args); },
  });
  return result;
}
for (const host of ['app.foodchainservice.com', 'sketchbiz.foodchainservice.com', 'theloft.foodchainservice.com']) {
  const old = policy(baseline, host), next = policy(worker, host);
  assert.deepEqual(next.imports, old.imports);
  assert.equal(next.routes.length, old.routes.length);
  const navigation = next.routes[0][0];
  for (const url of ['/', '/?campaign=launch']) {
    assert.equal(navigation.denylist.some(re => re.test(url)), host === 'app.foodchainservice.com');
  }
  for (const url of ['/signup', '/signup?plan=fcs-free', '/login', '/company', '/platform']) {
    assert.equal(navigation.denylist.some(re => re.test(url)), old.routes[0][0].denylist.some(re => re.test(url)));
  }
  for (const url of ['/platform-workspaces.html', '/platform-workspaces.html?x=1', '/downloads/test.apk', '/.well-known/a']) {
    assert.equal(navigation.denylist.some(re => re.test(url)), true);
  }
  assert.equal(next.routes[1][0]({ url: new URL('https://' + host + '/api/v1/test') }), true);
  assert.equal(next.routes[1][1].constructor.name, old.routes[1][1].constructor.name);
  const entries = new Map(next.precache.map(e => [e.url, e.revision]));
  for (const entry of old.precache) assert.equal(entries.has(entry.url), true);
  assert.equal(next.imports[0], '/sw-private-api-cache-cleanup.js');
}
console.log('PASS new central-root worker boundary; tenant and existing exclusions/API policy preserved');
