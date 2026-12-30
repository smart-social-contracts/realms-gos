import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { test } from 'node:test';

import { withPackageList } from './package-list.ts';

test('an upload ends with the list of its files, which pins them by checksum and size', async () => {
  const old = { path: 'realms-package.json', file: new Blob(['old']) };
  const out = await withPackageList([old, { path: 'manifest.json', file: new Blob(['{}']) }]);
  assert.deepEqual(out.map((f) => f.path), ['manifest.json', 'realms-package.json']);
  assert.deepEqual(JSON.parse(await out[1].file.text()), {
    kind: 'realms-gos/package',
    format: 1,
    files: [{ path: 'manifest.json', sha256: createHash('sha256').update('{}').digest('hex'), size: 2 }],
  });
});
