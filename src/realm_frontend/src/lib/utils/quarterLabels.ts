export type QuarterLabelInput = {
	index?: number | bigint | null;
	is_capital?: boolean;
	name?: string | null;
};

/** Longest own name the compact label shows whole; a longer one falls back to "Q<index>". */
const SHORT_NAME_MAX = 12;

/**
 * The name the realm gave the quarter (ggg_quarter_configure's `name`, such as a city's neighbourhood), or ''
 * when it has none of its own: the default "Quarter N" a quarter is registered with, or an internal
 * "<codex>-quarter-N" deploy name.
 */
export function quarterOwnName(quarter: QuarterLabelInput | null | undefined): string {
	const name = String(quarter?.name ?? '').trim();
	if (!name || /^quarter\s+\d+$/i.test(name) || /-quarter-\d+$/i.test(name)) return '';
	return name;
}

/** Human-readable quarter label: its own name when the realm gave it one, else "Quarter N". */
export function formatQuarterLabel(quarter: QuarterLabelInput | null | undefined): string {
	if (!quarter) return 'Quarter';
	// candid nat decodes to BigInt — normalize before comparing.
	const index = Number(quarter.index ?? 0);
	const own = quarterOwnName(quarter);
	// The candid QuarterInfoRecord (status()) has no is_capital field — only the
	// JSON endpoints carry it. The capital is always catalog index 0, so treat
	// index 0 as capital when the flag is absent.
	if (quarter.is_capital || index === 0) {
		return own ? `${own} (Capital)` : 'Quarter 0 (Capital)';
	}
	return own || `Quarter ${index}`;
}

/** Compact navbar label — fits a phone header: a short own name, else "Q<index>". */
export function formatQuarterShortLabel(quarter: QuarterLabelInput | null | undefined): string {
	if (!quarter) return 'Q';
	const own = quarterOwnName(quarter);
	if (own && own.length <= SHORT_NAME_MAX) return own;
	const index = Number(quarter.index ?? 0);
	return `Q${Number.isFinite(index) ? index : 0}`;
}
