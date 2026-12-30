import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { registryNamespacePath, registryUrlPath } from './registry-path.ts';

describe('registryUrlPath', () => {
	it('encodes each segment of an ordinary path', () => {
		assert.equal(registryUrlPath('ext/voting/1.0.0', 'frontend/dist/index.js'), 'ext/voting/1.0.0/frontend/dist/index.js');
		assert.equal(registryUrlPath('ext/voting/1.0.0', '/a file.js'), 'ext/voting/1.0.0/a%20file.js');
	});

	it('refuses a path that could name another file once read', () => {
		for (const path of ['../x.py', 'a/../b.py', 'a/./b.py', 'a//b.py', '%2e%2e/x.py', 'a%2fb.py', 'a\\b.py',
			'a.py?x=1', 'a.py#x', 'a\u0000b', '']) {
			assert.equal(registryUrlPath('ext/voting/1.0.0', path), null, path);
		}
	});

	it('refuses such a namespace too', () => {
		assert.equal(registryUrlPath('ext/../codex/x/1.0.0', 'a.py'), null);
		assert.equal(registryNamespacePath('ext/voting/1.0.0'), 'ext/voting/1.0.0');
		assert.equal(registryNamespacePath('ext/voting/..'), null);
	});
});
