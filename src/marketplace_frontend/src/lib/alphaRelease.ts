/** Whether this is an alpha release: My Purchases is shown as coming soon, and a developer license is asked for by email. */

export function isAlphaRelease(env: {
	alphaRelease?: string;
	envName?: string;
}): boolean {
	const explicit = (env.alphaRelease || '').trim().toLowerCase();
	if (explicit === 'true' || explicit === '1') return true;
	if (explicit === 'false' || explicit === '0') return false;
	const name = (env.envName || '').trim().toLowerCase();
	return name === 'staging' || name === 'demo' || name === 'test';
}
