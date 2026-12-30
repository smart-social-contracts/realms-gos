import { describe, expect, it } from 'vitest';
import { marketplaceStats } from './marketplace-stats';

describe('marketplaceStats', () => {
	it('leaves out the counts the marketplace tells its admins only, when it does not tell them', () => {
		const stats = marketplaceStats({ extensions_count: 12n, licenses_count: 0n, purchases_count: 0n });
		expect(stats.total_extensions).toBe(12);
		expect('total_developers' in stats).toBe(false);
		expect('total_purchases' in stats).toBe(false);
	});

	it('shows them when it tells them', () => {
		const stats = marketplaceStats({ extensions_count: 12n, licenses_count: 3n, purchases_count: 40n });
		expect(stats.total_developers).toBe(3);
		expect(stats.total_purchases).toBe(40);
	});
});
