/**
 * What a link to the power of attorney page (/delegations) opens. A link only opens a screen: ``?accept=<id>`` the
 * grants waiting for the member, with that one marked, and ``?delegate=`` the grant form, empty. Accepting a grant
 * or granting one is the member's own click there, with what they chose themselves.
 */
export type DelegationLink = { section: 'poa-pending'; accept: string } | { section: 'poa-grant' } | null;

export function delegationLink(params: URLSearchParams): DelegationLink {
	const accept = (params.get('accept') || '').trim();
	if (accept) return { section: 'poa-pending', accept };
	if (params.has('delegate')) return { section: 'poa-grant' };
	return null;
}
