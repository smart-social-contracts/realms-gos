import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import { isAlphaRelease } from './alphaRelease.ts';

describe('isAlphaRelease', () => {
	it('is on for staging, demo, and test when the flag is unset', () => {
		assert.equal(isAlphaRelease({ envName: 'staging' }), true);
		assert.equal(isAlphaRelease({ envName: 'demo' }), true);
		assert.equal(isAlphaRelease({ envName: 'test' }), true);
	});

	it('is off for production and when no environment is set', () => {
		assert.equal(isAlphaRelease({ envName: 'production' }), false);
		assert.equal(isAlphaRelease({}), false);
	});

	it('lets an explicit flag override the environment', () => {
		assert.equal(isAlphaRelease({ envName: 'production', alphaRelease: 'true' }), true);
		assert.equal(isAlphaRelease({ envName: 'staging', alphaRelease: 'false' }), false);
		assert.equal(isAlphaRelease({ alphaRelease: '1' }), true);
		assert.equal(isAlphaRelease({ alphaRelease: '0' }), false);
	});

	it('is forced on in the released bundle, which has no environment name', () => {
		const release = readFileSync(
			new URL('../../../../.github/workflows/release.yml', import.meta.url),
			'utf8'
		);
		assert.match(release, /VITE_ALPHA_RELEASE=true npm run build/);
	});
});
