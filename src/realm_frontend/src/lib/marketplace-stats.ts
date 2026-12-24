// The counts a realm shows from its marketplace's status. The marketplace tells its licence and purchase counts to its
// admins only and puts 0 in their place for anyone else, so there a 0 is no count: those two are left out unless they
// are above 0. The listing count is public.

function count(v: unknown): number {
	if (typeof v === 'bigint') return Number(v);
	if (typeof v === 'number') return v;
	if (v == null) return 0;
	const n = Number(v);
	return Number.isFinite(n) ? n : 0;
}

export type MarketplaceStats = {
	total_extensions: number;
	total_developers?: number;
	total_purchases?: number;
	total_revenue_e8s?: number;
	platform_earnings_e8s?: number;
};

export function marketplaceStats(status: Record<string, unknown>): MarketplaceStats {
	const developers = count(status.licenses_count);
	const purchases = count(status.purchases_count);
	return {
		total_extensions: count(status.extensions_count),
		...(developers > 0 ? { total_developers: developers } : {}),
		...(purchases > 0 ? { total_purchases: purchases } : {}),
		total_revenue_e8s: 0,
		platform_earnings_e8s: 0,
	};
}
