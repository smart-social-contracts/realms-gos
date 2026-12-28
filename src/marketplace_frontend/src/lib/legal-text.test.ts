import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import { portalPage, readLegalText } from './legal-text.ts';

const BLOCKS = [{ kind: 'title', text: 'Terms of Use' }, { kind: 'text', runs: [{ text: 'Be kind.' }] }];

describe('the Terms of Use and the Privacy Policy', () => {
	it("are what the platform's registry holds", async () => {
		const asked: string[] = [];
		const ask = async (args: string) => {
			asked.push(args);
			return JSON.stringify({ success: true, version: 2, blocks: BLOCKS });
		};
		assert.deepEqual(await readLegalText('terms', ask), BLOCKS);
		assert.deepEqual(asked, ['{"doc":"terms"}']);
		assert.deepEqual(await readLegalText('privacy', async () => '{"success": true, "version": 0, "blocks": []}'), []);
		const older = async () => { throw new Error("Canister abc has no query method 'get_legal_text'"); };
		assert.deepEqual(await readLegalText('privacy', older), []);
	});

	it('are an error, never a text of this site, when the registry refuses, fails or is not named', async () => {
		await assert.rejects(readLegalText('terms', async () => '{"success": false, "error": "no"}'), /no/);
		await assert.rejects(readLegalText('terms', async () => { throw new Error('offline'); }), /offline/);
		await assert.rejects(readLegalText('terms'), /does not name the platform's realm registry/);
	});

	it("are on the environment's portal too", () => {
		assert.equal(portalPage('production', 'terms'), 'https://gos.earth/terms');
		assert.equal(portalPage('demo', 'privacy'), 'https://demo.gos.earth/privacy');
		assert.equal(portalPage('local', 'terms'), '');
	});

	it('come from the registry that each sheet with a portal names', () => {
		const ids = ['casals.json', 'casals.staging.json', 'casals.demo.json'].map((file) => {
			const text = readFileSync(new URL(`../../../../${file}`, import.meta.url), 'utf8');
			assert.match(text, /marketplace_backend[^}]*realm_registry_backend[^}]*\$env\.realm_registry/, file);
			const [env] = Object.values<Record<string, string>>(JSON.parse(text).environments);
			assert.match(env.realm_registry, /^([a-z0-9]{5}-){4}cai$/, file);
			return env.realm_registry;
		});
		assert.equal(new Set(ids).size, 3);
	});
});
