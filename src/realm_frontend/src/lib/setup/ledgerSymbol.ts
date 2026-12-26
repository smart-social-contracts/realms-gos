import { Actor, HttpAgent } from '@icp-sdk/core/agent';
import { IDL } from '@icp-sdk/core/candid';

const icrc1IdlFactory: IDL.InterfaceFactory = ({ IDL: idl }) =>
	idl.Service({
		icrc1_symbol: idl.Func([], [idl.Text], ['query']),
		icrc1_decimals: idl.Func([], [idl.Nat8], ['query'])
	});

/** The ICRC-1 ledger a founder typed or chose, asked anonymously. */
async function ledgerActor(ledgerId: string) {
	const ledger = ledgerId.trim();
	if (!ledger) throw new Error('Enter a ledger canister id');
	// Anonymous: a portal-scoped delegation only signs for the realm's own canisters.
	const local = ['localhost', '127.0.0.1'].some((h) => globalThis.location?.hostname?.includes(h));
	const agent = await HttpAgent.create({ verifyQuerySignatures: false, shouldFetchRootKey: local });
	return Actor.createActor(icrc1IdlFactory, { agent, canisterId: ledger });
}

/** Read `icrc1_symbol` from a ledger the founder typed. */
export async function lookupLedgerSymbol(ledgerId: string): Promise<string> {
	const symbol = await (await ledgerActor(ledgerId)).icrc1_symbol();
	const text = String(symbol || '').trim();
	if (!text) throw new Error('The ledger did not return a symbol');
	return text;
}

/** Read `icrc1_decimals` from a ledger: the decimals the realm's currency counts in when it is paid through it. */
export async function lookupLedgerDecimals(ledgerId: string): Promise<number> {
	const decimals = Number(await (await ledgerActor(ledgerId)).icrc1_decimals());
	if (!Number.isInteger(decimals) || decimals < 0) throw new Error('The ledger did not return its decimals');
	return decimals;
}
