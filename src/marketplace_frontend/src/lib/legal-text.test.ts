import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import { acceptedBefore, readLegalText, rememberAccepted } from './legal-text.ts';

const BLOCKS = [{ kind: 'title', text: 'Terms of Use' }, { kind: 'text', runs: [{ text: 'Be kind.' }] }];

describe('the Terms of Use, the Privacy Policy and the Developer Terms', () => {
	it("are what the marketplace's backend holds", async () => {
		const asked: string[] = [];
		const ask = async (args: string) => {
			asked.push(args);
			return JSON.stringify({ success: true, version: 2, blocks: BLOCKS, versions: [5, 7] });
		};
		assert.deepEqual(await readLegalText('terms', ask), { blocks: BLOCKS, name: '2:7' });
		assert.deepEqual(asked, ['{"doc":"terms"}']);
		const none = async () => '{"success": true, "version": 0, "blocks": [], "versions": []}';
		assert.deepEqual((await readLegalText('privacy', none)).blocks, []);
		const older = async () => { throw new Error("Canister abc has no query method 'get_legal_text'"); };
		assert.deepEqual((await readLegalText('privacy', older)).blocks, []);
	});

	it('are an error, never a text of this site, when the backend refuses or fails', async () => {
		await assert.rejects(readLegalText('terms', async () => '{"success": false, "error": "no"}'), /no/);
		await assert.rejects(readLegalText('terms', async () => { throw new Error('offline'); }), /offline/);
		await assert.rejects(readLegalText('developer', () => new Promise<string>(() => {}), 20), /no answer in time/);
	});

	it('are accepted once by each account of a browser, and again when they change', () => {
		const kept = new Map<string, string>();
		const before = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
		const store = (value: unknown) => Object.defineProperty(globalThis, 'localStorage', { value, configurable: true });
		const terms = { blocks: BLOCKS as never, name: '1:5' };
		try {
			store({ getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => kept.set(k, v), removeItem: (k: string) => kept.delete(k) });
			assert.equal(acceptedBefore(terms, 'ann'), false);
			assert.equal(acceptedBefore({ blocks: [], name: '0:undefined' }, 'ann'), true, 'nothing to accept');
			rememberAccepted(terms, 'ann', true);
			assert.equal(acceptedBefore(terms, 'ann'), true);
			assert.equal(acceptedBefore(terms, 'bob'), false, 'another account of the same browser');
			assert.equal(acceptedBefore({ ...terms, name: '1:6' }, 'ann'), false, 'version 1 of a backend set up again');
			rememberAccepted(terms, 'ann', false);
			assert.equal(acceptedBefore(terms, 'ann'), false);
			store(null);
			rememberAccepted(terms, 'ann', true);
			assert.equal(acceptedBefore(terms, 'ann'), false, 'no storage: it asks each time');
		} finally {
			if (before) Object.defineProperty(globalThis, 'localStorage', before);
			else delete (globalThis as { localStorage?: unknown }).localStorage;
		}
	});

	it('are asked for before a license is requested and before a package is published', () => {
		const page = (name: string) => readFileSync(new URL(`../routes/(account)/${name}/+page.svelte`, import.meta.url), 'utf8');
		assert.match(page('developer'), /<DeveloperTerms bind:accepted=\{termsAccepted\}>[\s\S]*<\/DeveloperTerms>\s*\{#if termsAccepted\}\s*\{#if ALPHA_RELEASE[\s\S]*licenseRequestMailto\(/);
		assert.match(page('upload'), /<DeveloperTerms bind:accepted=\{termsAccepted\} \/>[\s\S]*\|\| !termsAccepted\} on:click=\{startUpload\}/);
	});
});
