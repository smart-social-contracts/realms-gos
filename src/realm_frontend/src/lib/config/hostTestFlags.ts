export function defaultDisableMonetaryTokens(network?: string | null): boolean {
	const n = (network || '').trim().toLowerCase();
	return n === 'staging' || n === 'demo' || n === 'test';
}

export function resolveDisableMonetaryTokens(
	explicit: boolean | null | undefined,
	network?: string | null
): boolean {
	if (typeof explicit === 'boolean') return explicit;
	return defaultDisableMonetaryTokens(network);
}

/** A custom ledger is the founder's own choice, so only the catalog's monetary tokens are ever disabled. */
export function isTokenChoiceSelectable(monetary: boolean, monetaryDisabled: boolean): boolean {
	return !(monetary && monetaryDisabled);
}

export function monetaryUnavailableLabel(locale: string): string {
	const id = (locale || '').trim().toLowerCase();
	if (id === 'es' || id.startsWith('es-')) {
		return 'No disponible en esta demo';
	}
	return 'Not available in this demo';
}
