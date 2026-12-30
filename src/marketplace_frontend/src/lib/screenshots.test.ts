import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { screenshotFiles } from './package-digest.ts';

describe('screenshotFiles', () => {
	it('takes a listing’s screenshots from its own package, not from the namespace it names', () => {
		const lookalike = { extension_id: 'voting-official', version: '1.0.0', screenshots: 'shot.png, more/two.png',
			file_registry_namespace: 'ext/voting/1.0.0' };
		assert.deepEqual(screenshotFiles('ext', lookalike), { namespace: 'ext/voting-official/1.0.0',
			paths: ['shot.png', 'more/two.png'] });
	});

	it('has none without an id and a version', () => {
		assert.deepEqual(screenshotFiles('ext', { screenshots: 'shot.png' }), { namespace: '', paths: [] });
		assert.deepEqual(screenshotFiles('ext', { extension_id: 'voting', screenshots: 'shot.png' }), { namespace: '', paths: [] });
	});
});
