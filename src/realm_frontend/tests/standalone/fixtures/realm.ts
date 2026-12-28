// A standalone local realm (scripts/e2e_standalone_realm.py) opened the way a federation portal
// opens it: a host page embeds the realm with ?portal=1 and answers its portal bridge, signing
// delegations with the founder's key. No Internet Identity and no test-mode login involved.
import http from 'node:http';
import { readFileSync } from 'node:fs';
import type { AddressInfo } from 'node:net';
import { test, type FrameLocator, type Page } from '@playwright/test';
import { Actor, HttpAgent, type SignIdentity } from '@icp-sdk/core/agent';
import { DelegationChain, Ed25519KeyIdentity } from '@icp-sdk/core/identity';

export interface StandaloneRealm {
	network_url: string;
	realm_url: string;
	realm_backend: string;
	realm_frontend: string;
	file_registry: string;
	marketplace: string;
	token_ledger: string;
	founder: string;
	founder_seed: string;
	/** An invite code for the people the specs make: the realm takes members by invitation (syntropia). */
	invite_code: string;
	name: string;
	/** The icp identity that deployed the realm (a standalone realm's file names it). */
	identity?: string;
	codex?: string;
	/** What the realm's registry says people accept before they join (scripts/e2e_standalone_realm.py). */
	join_text?: { text: string; blocks: { text: string }[] };
	extensions?: Record<string, string>;
}

export function loadRealm(): StandaloneRealm {
	const path = process.env.REALM_JSON || '/tmp/e2e/realm.json';
	return JSON.parse(readFileSync(path, 'utf8')) as StandaloneRealm;
}

/** A local replica signs with a root key the agent must fetch; the live networks' key is built in. */
export function needsRootKey(networkUrl: string): boolean {
	return !networkUrl.startsWith('https://');
}

export function founderIdentity(realm: StandaloneRealm): Ed25519KeyIdentity {
	return Ed25519KeyIdentity.generate(Uint8Array.from(Buffer.from(realm.founder_seed, 'hex')));
}

/** A second person, with a key of their own, for the specs that need one beside the founder. */
export function memberIdentity(): Ed25519KeyIdentity {
	return Ed25519KeyIdentity.generate(new Uint8Array(32).fill(7));
}

function hostHtml(realm: StandaloneRealm, path: string): string {
	const sep = path.includes('?') ? '&' : '?';
	return `<!doctype html>
<html><head><meta charset="utf-8"><title>Realms portal (e2e)</title>
<style>html,body{margin:0;height:100%}iframe{border:0;width:100%;height:100%}</style></head>
<body>
<iframe id="realm" src="${realm.realm_url}${path}${sep}portal=1"></iframe>
<script>
  const realm = document.getElementById('realm');
  window.addEventListener('message', (ev) => {
    if (ev.source !== realm.contentWindow || ev.data?.type !== 'bridge:hello') return;
    const channel = new MessageChannel();
    channel.port1.onmessage = async (m) => {
      const msg = m.data || {};
      if (msg.type === 'auth:request-delegation') {
        const signed = await window.__signDelegation(msg.payload.sessionPublicKeyDer);
        channel.port1.postMessage({
          type: 'auth:delegation',
          payload: { ...signed, backendCanisterId: ${JSON.stringify(realm.realm_backend)} },
        });
      }
    };
    realm.contentWindow.postMessage({ type: 'bridge:init' }, '*', [channel.port2]);
    channel.port1.postMessage({
      type: 'config:realm',
      payload: {
        backendCanisterId: ${JSON.stringify(realm.realm_backend)},
        frontendCanisterId: ${JSON.stringify(realm.realm_frontend)},
        env: 'local',
        path: ${JSON.stringify(path)},
      },
    });
  });
</script>
</body></html>`;
}

/** Serve the portal host page; returns its URL and a close function. */
export async function startPortalHost(
	realm: StandaloneRealm,
	path: string
): Promise<{ url: string; close: () => Promise<void> }> {
	const html = hostHtml(realm, path);
	const server = http.createServer((_req, res) => {
		res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
		res.end(html);
	});
	await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
	const { port } = server.address() as AddressInfo;
	return {
		url: `http://localhost:${port}/`,
		close: () => new Promise<void>((resolve) => server.close(() => resolve()))
	};
}

/** Let `page` sign delegations as `identity` for the portal host. */
export async function exposeSigner(page: Page, identity: Ed25519KeyIdentity): Promise<void> {
	await page.exposeFunction('__signDelegation', async (sessionPublicKeyDer: number[]) => {
		const der = new Uint8Array(sessionPublicKeyDer);
		const sessionKey = { toDer: () => der, rawKey: der, derKey: der } as never;
		const expiresAt = Date.now() + 60 * 60 * 1000;
		const chain = await DelegationChain.create(identity, sessionKey, new Date(expiresAt));
		return { delegation: chain.toJSON(), expiresAt };
	});
}

// Pages that saw a request fail with ERR_NETWORK_CHANGED since they were last opened, and pages reloaded for it since.
const networkChanged = new WeakSet<Page>();
const reloaded = new WeakSet<Page>();
const watched = new WeakSet<Page>();

/** Open `path` of the realm inside the portal host; returns the realm's frame. */
export async function openInPortal(
	page: Page,
	realm: StandaloneRealm,
	path: string
): Promise<{ frame: FrameLocator; close: () => Promise<void> }> {
	if (!watched.has(page)) {
		watched.add(page);
		page.on('requestfailed', (request) => {
			if (request.failure()?.errorText.includes('ERR_NETWORK_CHANGED')) networkChanged.add(page);
		});
	}
	networkChanged.delete(page);
	reloaded.delete(page);
	const host = await startPortalHost(realm, path);
	await page.goto(host.url);
	return { frame: page.frameLocator('#realm'), close: host.close };
}

/**
 * Chromium reports a change of the host's network (a Docker veth coming or going) as a request failed with
 * ERR_NETWORK_CHANGED, and the realm then shows "Something went wrong" with a "Refresh page" button. That is a
 * problem of the machine, not of the realm: load the page once more and record that in the report. It does so only
 * when such a request failed, and once per open of the page, so any other error stays visible to the test that
 * meets it. Returns whether it reloaded.
 */
export async function reloadIfInterrupted(page: Page, frame: FrameLocator): Promise<boolean> {
	if (!networkChanged.has(page) || reloaded.has(page)) return false;
	if (
		!(await frame
			.getByRole('button', { name: 'Refresh page' })
			.isVisible()
			.catch(() => false))
	)
		return false;
	reloaded.add(page);
	const description = `reloaded ${page.url()}: the host's network changed (ERR_NETWORK_CHANGED)`;
	test.info().annotations.push({ type: 'workaround', description });
	console.log(`[workaround] ${description}`);
	await page.reload();
	return true;
}

const opsIdl = ({ IDL }: { IDL: typeof import('@icp-sdk/core/candid').IDL }) =>
	IDL.Service({
		read: IDL.Func([IDL.Text, IDL.Text], [IDL.Text], ['query']),
		run: IDL.Func([IDL.Text, IDL.Text], [IDL.Text], [])
	});

type OpKind = 'read' | 'run';

async function callOp(
	kind: OpKind,
	realm: StandaloneRealm,
	name: string,
	args: Record<string, unknown>,
	identity?: SignIdentity
): Promise<Record<string, unknown>> {
	const agent = await HttpAgent.create({
		host: realm.network_url,
		identity,
		shouldFetchRootKey: needsRootKey(realm.network_url)
	});
	const actor = Actor.createActor<Record<OpKind, (n: string, a: string) => Promise<string>>>(
		opsIdl as never,
		{ agent, canisterId: realm.realm_backend }
	);
	return JSON.parse(await actor[kind](name, JSON.stringify(args)));
}

/** A read operation of the realm, as anonymous or, with ``identity``, as that member. */
export function readOp(
	realm: StandaloneRealm,
	name: string,
	args: Record<string, unknown> = {},
	identity?: SignIdentity
) {
	return callOp('read', realm, name, args, identity);
}

/** An operation that changes the realm, as ``identity``. */
export function runOp(
	realm: StandaloneRealm,
	name: string,
	args: Record<string, unknown>,
	identity: SignIdentity
) {
	return callOp('run', realm, name, args, identity);
}
