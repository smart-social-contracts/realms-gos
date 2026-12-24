import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { billingOrigin, completedPolicy, inlineScripts, pageProblems, scriptHash, withPolicy } from '../../scripts/write-csp.js';

const assets = readFileSync(new URL('../../static/.ic-assets.json5', import.meta.url), 'utf8');
const committed = assets.match(/"Content-Security-Policy": "([^"]+)"/)![1];
const directive = (policy: string, name: string) => policy.split(';').find((d) => d.startsWith(`${name} `)) ?? '';

test('the committed policy names the page’s own sources only', () => {
  assert.equal(directive(committed, 'script-src'), "script-src 'self'");
  assert.equal(directive(committed, 'connect-src'), "connect-src 'self' https://icp-api.io https://*.icp0.io");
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
  assert.equal(directive(policy, 'connect-src'), "connect-src 'self' https://icp-api.io https://*.icp0.io https://billing.example.org");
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
