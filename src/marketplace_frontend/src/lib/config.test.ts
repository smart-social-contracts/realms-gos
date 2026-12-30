import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { CONFIG, TEST_BUILD, TEST_MODE, readFlag, runtimeSetting, webAddress } from './config.ts';

// /canister_ids.js is what Casals writes at deploy time; the build env is empty
// under Casals, so every canister id the SPA needs must come from here.
describe('runtimeSetting', () => {
  it('reads the id the orchestrator wrote', () => {
    assert.equal(
      runtimeSetting('marketplace_backend', { marketplace_backend: 'gudgy-daaaa-aaaap-quz2a-cai' }),
      'gudgy-daaaa-aaaap-quz2a-cai'
    );
  });

  it('reads the forum URL the orchestrator wrote', () => {
    assert.equal(
      runtimeSetting('forum_url', { forum_url: 'https://forum.staging.realmsgos.org' }),
      'https://forum.staging.realmsgos.org'
    );
  });

  it('is empty when the key, the object or the value is missing', () => {
    assert.equal(runtimeSetting('marketplace_backend', {}), '');
    assert.equal(runtimeSetting('marketplace_backend', undefined), '');
    assert.equal(runtimeSetting('marketplace_backend', { marketplace_backend: '  ' }), '');
    assert.equal(runtimeSetting('marketplace_backend', { marketplace_backend: 42 }), '');
  });
});

describe('CONFIG.forum_url', () => {
  it('is empty when canister_ids.js does not name a forum', () => {
    assert.equal(CONFIG.forum_url, '');
  });

  it('is a web address or nothing', () => {
    assert.equal(webAddress('https://forum.staging.realmsgos.org'), 'https://forum.staging.realmsgos.org');
    assert.equal(webAddress('http://forum.local.localhost:8421'), 'http://forum.local.localhost:8421');
    for (const v of ['', '$env.forum_url', 'https://$env.forum_host', 'forum.realmsgos.org', 'javascript:alert(1)']) {
      assert.equal(webAddress(v), '', v);
    }
  });
});

describe('billing_service_url', () => {
  it('is empty unless the build names one: no address, no card payment', () => {
    assert.equal(CONFIG.billing_service_url, '');
  });
});

describe('the test sign-in', () => {
  const sources = (testBuild: boolean, search: string) => {
    const kept = new Set<string>();
    return {
      testBuild,
      env: {},
      search,
      stored: (key: string) => (kept.has(key) ? '1' : null),
      store: (key: string) => void kept.add(key),
    };
  };

  it('is off in any build but a test build, whatever the URL says', () => {
    const s = sources(false, '?testmode=1&ii_bypass=1');
    assert.equal(readFlag(s, 'VITE_TEST_MODE', 'testmode'), false);
    assert.equal(readFlag(s, 'VITE_TEST_MODE_II_BYPASS', 'ii_bypass'), false);
    assert.equal(readFlag({ ...s, env: { VITE_TEST_MODE: 'true' } }, 'VITE_TEST_MODE', 'testmode'), false);
  });

  it('turns on in a test build by the URL, and stays on for the tab', () => {
    const s = sources(true, '?testmode=1');
    assert.equal(readFlag(s, 'VITE_TEST_MODE', 'testmode'), true);
    assert.equal(readFlag({ ...s, search: '' }, 'VITE_TEST_MODE', 'testmode'), true);
    assert.equal(readFlag({ ...s, search: '' }, 'VITE_TEST_MODE_II_BYPASS', 'ii_bypass'), false);
  });

  it('is off here, where no build defined the constant', () => {
    assert.equal(TEST_BUILD, false);
    assert.equal(TEST_MODE, false);
  });
});
