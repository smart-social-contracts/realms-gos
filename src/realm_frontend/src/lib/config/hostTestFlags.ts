import { CUSTOM_TOKEN_ID, type SharedTokenOption } from '$lib/setup/sharedTokens';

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

/**
 * Whether the founder can choose a catalog token: not one the realm does not offer, nor real money where the realm
 * disables it. A custom ledger is the founder's own choice and always stays open.
 */
export function isTokenChoiceSelectable(
	token: { monetary: boolean; available: boolean } | undefined,
	monetaryDisabled: boolean
): boolean {
	return !token || (token.available && !(token.monetary && monetaryDisabled));
}

/** The token step continues with a token the founder may still choose, or a custom one that is filled in. */
export function isTokenContinueDisabled(
	busy: boolean,
	choice: string,
	options: SharedTokenOption[],
	monetaryDisabled: boolean,
	custom: string[]
): boolean {
	if (busy || !choice) return true;
	if (choice === CUSTOM_TOKEN_ID) return custom.some((value) => !value.trim());
	return !isTokenChoiceSelectable(options.find((token) => token.id === choice), monetaryDisabled);
}
