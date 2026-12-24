import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { isPrincipalText } from './principal-text.ts';

describe('isPrincipalText', () => {
  it('takes principals in their textual form', () => {
    for (const text of ['rrkah-fqaaa-aaaaa-aaaaq-cai', 'aaaaa-aa', '2vxsx-fae', 'ryjl3-tyaaa-aaaaa-aaaba-cai',
                        '7fmw5-dyg37-hqjg5-w3eyf-vqz6d-kzune-cfq7l-hawuw-ktesm-e3poz-7ae']) {
      assert.equal(isPrincipalText(text), true, text);
    }
  });

  it('refuses anything else', () => {
    for (const text of ['', 'fr-1', 'evil.example/x?', 'rrkah-fqaaa-aaaaa-aaaaq-caj', 'RRKAH-FQAAA-AAAAA-AAAAQ-CAI',
                        'rrkahfqaaaaaaaaaaaaqcai', ' rrkah-fqaaa-aaaaa-aaaaq-cai', null, undefined, 42]) {
      assert.equal(isPrincipalText(text), false, String(text));
    }
  });
});
