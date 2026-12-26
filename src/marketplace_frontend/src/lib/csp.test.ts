import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { HttpAgent } from '@icp-sdk/core/agent';
import { billingOrigin, completedPolicy, inlineScripts, pageProblems, scriptHash, withPolicy } from '../../scripts/write-csp.js';

const assets = readFileSync(new URL('../../static/.ic-assets.json5', import.meta.url), 'utf8');
const committed = assets.match(/"Content-Security-Policy": "([^"]+)"/)![1];
const directive = (policy: string, name: string) => policy.split(';').find((d) => d.startsWith(`${name} `)) ?? '';

test('the committed policy names the page’s own sources only', () => {
  assert.equal(directive(committed, 'script-src'), "script-src 'self'");
  assert.equal(directive(committed, 'connect-src'), "connect-src 'self' https://icp0.io https://ic0.app https://icp-api.io https://*.icp0.io");
  assert.equal(directive(committed, 'font-src'), "font-src 'self'");
  assert.doesNotMatch(committed, /unsafe-eval|localhost|billing|\*;|\* /);
});

test('a release build runs its own inline scripts by hash and reaches no billing service or localhost', () => {
  const policy = completedPolicy(committed, { hashes: ["'sha256-AAAA'"], billing: '', local: false });
  assert.equal(directive(policy, 'script-src'), "script-src 'self' 'sha256-AAAA'");
  assert.doesNotMatch(directive(policy, 'script-src'), /unsafe/);
  assert.doesNotMatch(policy, /localhost|unsafe-eval/);
  assert.match(policy, /upgrade-insecure-requests/);
});

test('the billing service is reached only when the build names it, over https', () => {
  assert.equal(billingOrigin({}, false), '');
  assert.equal(billingOrigin({ BILLING_SERVICE_URL: 'https://billing.example.org/api/v1' }, false), 'https://billing.example.org');
  assert.equal(billingOrigin({ VITE_BILLING_SERVICE_URL: 'https://pay.example.org' }, false), 'https://pay.example.org');
  assert.throws(() => billingOrigin({ BILLING_SERVICE_URL: 'http://billing.example.org' }, false), /not an https address/);
  const policy = completedPolicy(committed, { hashes: [], billing: 'https://billing.example.org', local: false });
  assert.equal(directive(policy, 'connect-src'), "connect-src 'self' https://icp0.io https://ic0.app https://icp-api.io https://*.icp0.io https://billing.example.org");
});

test('a local build reaches this machine’s replica over http', () => {
  const policy = completedPolicy(committed, { hashes: [], billing: '', local: true });
  assert.match(directive(policy, 'connect-src'), / http:\/\/localhost:\* http:\/\/\*\.localhost:\* http:\/\/127\.0\.0\.1:\*$/);
  assert.match(directive(policy, 'img-src'), /http:\/\/\*\.localhost:\*/);
  assert.doesNotMatch(policy, /upgrade-insecure-requests/);
});

test('the build stops on what the policy would refuse', () => {
  assert.deepEqual(pageProblems('index.html', '<script src="/_app/start.js"></script><link rel="stylesheet" href="/tabler/x.css">'), []);
  assert.equal(pageProblems('a.html', '<button onclick="go()">x</button>').length, 1);
  assert.equal(pageProblems('a.html', '<a href="javascript:go()">x</a>').length, 1);
  assert.equal(pageProblems('a.html', '<script src="https://cdn.example.org/x.js"></script>').length, 1);
  assert.equal(pageProblems('a.html', '<link rel="stylesheet" href="//fonts.example.org/f.css">').length, 1);
  assert.equal(pageProblems('a.css', '@font-face{src:url("https://fonts.example.org/f.woff2")}').length, 1);
  assert.deepEqual(pageProblems('a.css', '@font-face{src:url("./fonts/f.woff2")}'), []);
});

test('the inline scripts are hashed as the browser hashes them, and written into the one policy', () => {
  const [text] = inlineScripts('<script src="/canister_ids.js"></script><script>\n\tstart();\n</script>');
  assert.equal(text, '\n\tstart();\n');
  assert.match(scriptHash(text), /^'sha256-[A-Za-z0-9+/]{43}='$/);
  const written = withPolicy(assets, (policy) => completedPolicy(policy, { hashes: [scriptHash(text)], billing: '', local: false }));
  assert.match(written, new RegExp(`script-src 'self' ${scriptHash(text).replace(/[+/]/g, '\\$&')};`));
});

test('the built page, when there is one, holds nothing the policy refuses', () => {
  let html: string;
  try {
    html = readFileSync(new URL('../../dist/index.html', import.meta.url), 'utf8');
  } catch {
    return; // no build in this checkout
  }
  assert.deepEqual(pageProblems('index.html', html), []);
});

/** Whether `policy`'s connect-src lets a page at `page` call `url` (CSP source matching, for the sources it uses). */
function connectAllows(policy: string, page: string, url: string): boolean {
  const target = new URL(url);
  return directive(policy, 'connect-src').split(' ').slice(1).some((source) => {
    if (source === "'self'") return target.origin === new URL(page).origin;
    const [, scheme, anySubdomain, host, port] = /^(https?):\/\/(\*\.)?([^:/]+)(?::(\d+|\*))?$/.exec(source) ?? [];
    if (!scheme || target.protocol !== `${scheme}:`) return false;
    const hostMatches = anySubdomain ? target.hostname.endsWith(`.${host}`) : target.hostname === host;
    return hostMatches && (port === '*' || (port ?? '') === target.port);
  });
}

/** The address the canister agent calls when it is made without a host, on a page at `page` (its own choice). */
function agentHostFor(page: string): string {
  (globalThis as any).window = { location: new URL(page) };
  try {
    return new HttpAgent({}).host.toString();
  } finally {
    delete (globalThis as any).window;
  }
}

test('the canister agent reaches its host from every address the page is served at', () => {
  const release = completedPolicy(committed, { hashes: [], billing: '', local: false });
  const local = completedPolicy(committed, { hashes: [], billing: '', local: true });
  const id = 'lqy7q-dh777-77777-aaaaq-cai';
  for (const [page, calls] of [
    [`https://${id}.icp0.io/`, 'https://icp0.io/'],
    [`https://${id}.raw.icp0.io/`, 'https://icp0.io/'],
    [`https://${id}.ic0.app/`, 'https://ic0.app/'],
    ['https://realmsgos.org/', 'https://icp-api.io/'],
    ['https://demo.realmsgos.org/', 'https://icp-api.io/'],
  ]) {
    assert.equal(agentHostFor(page), calls, page);
    assert.ok(connectAllows(release, page, calls), `a release build lets a page at ${page} call ${calls}`);
    // and the file registry's gateway, where the page reads packages
    assert.ok(connectAllows(release, page, `https://${id}.icp0.io/ext/voting/1.0.0/manifest.json`), page);
  }
  const onThisMachine = `http://${id}.localhost:4943/`;
  assert.equal(agentHostFor(onThisMachine), 'http://localhost:4943/');
  assert.ok(connectAllows(local, onThisMachine, 'http://localhost:4943/'));
  assert.ok(connectAllows(local, onThisMachine, `http://${id}.localhost:4943/ext/voting/1.0.0/manifest.json`));
  assert.ok(!connectAllows(release, onThisMachine, 'http://localhost:4943/'), 'a release build reaches no localhost');
});
