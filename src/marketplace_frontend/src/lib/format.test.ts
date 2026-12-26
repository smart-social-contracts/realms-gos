import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { formatPrice, icpToE8s } from './format.ts';

describe('a price, from the upload form to the listing page', () => {
	it('is entered in ICP and stored as the same ICP in e8s', () => {
		assert.equal(icpToE8s('5'), 500_000_000n);
		assert.equal(icpToE8s('1.5'), 150_000_000n);
		assert.equal(icpToE8s('0.00000001'), 1n);
		assert.equal(icpToE8s(''), 0n);
		assert.equal(formatPrice(Number(icpToE8s('5'))), '5.00 ICP'); // what the page shows for what was entered
	});

	it('refuses what is not ICP with at most 8 decimals', () => {
		for (const text of ['-1', '1.000000001', 'abc', '1e3', '1,5']) assert.equal(icpToE8s(text), null, text);
	});
});
