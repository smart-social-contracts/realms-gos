/**
 * Which bar a realm's pages show: "Staging: test environment" on staging, "Demo with simulated data" on the demo, none
 * anywhere else.
 *
 * The environment is `gos_environment` of `/canister_ids.js`, which the platform's sheet writes for the portal and for
 * every realm. A realm set up before that marker has only its own network to go by; a staging realm's says `ic`, as
 * production's does, so there only the marker can tell.
 */
export type EnvironmentBar = 'staging' | 'demo' | null;

export function environmentBar(
	network: string | null | undefined,
	marker: unknown = (globalThis as { __CANISTER_IDS?: Record<string, unknown> }).__CANISTER_IDS?.gos_environment
): EnvironmentBar {
	const environment = String(marker || network || '')
		.trim()
		.toLowerCase();
	return environment === 'staging' || environment === 'demo' ? environment : null;
}
