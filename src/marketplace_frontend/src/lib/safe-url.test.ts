import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { httpsUrl } from './safe-url.ts';

describe('httpsUrl', () => {
  it('passes an absolute https URL', () => {
    assert.equal(httpsUrl('https://checkout.stripe.com/c/pay/cs_1'), 'https://checkout.stripe.com/c/pay/cs_1');
    assert.equal(httpsUrl('  https://example.org/report.pdf '), 'https://example.org/report.pdf');
  });

  it('passes nothing else', () => {
    for (const value of ['javascript:alert(1)', 'JAVASCRIPT:alert(1)', 'data:text/html,x', 'http://example.org/',
                         'example.org', '//example.org/x', '', '   ', 'https://', null, undefined, 42]) {
      assert.equal(httpsUrl(value), '', String(value));
    }
  });
});
