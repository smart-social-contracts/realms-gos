#!/usr/bin/env node
/**
 * postbuild: complete the marketplace page's Content-Security-Policy for this build (static/.ic-assets.json5 says what
 * each part is for) and write it into dist/.ic-assets.json5, the file a deploy applies:
 *   - script-src gets the sha256 of each inline script the built pages hold;
 *   - connect-src gets the billing service's origin when the build names one (BILLING_SERVICE_URL or
 *     VITE_BILLING_SERVICE_URL, which turns card payments on);
 *   - a local build (MARKETPLACE_BUILD_VARIANT=test) also reaches this machine's replica (localhost), over http.
 * The build fails when the pages hold what the policy refuses: an inline handler, a javascript: link, or a script,
 * stylesheet or font from another website.
 */
import { createHash } from 'crypto';
import { readFileSync, readdirSync, writeFileSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';
import dotenv from 'dotenv';
import { loadEnv } from 'vite';

const LOCAL_HOSTS = ['http://localhost:*', 'http://*.localhost:*', 'http://127.0.0.1:*'];
const INLINE_SCRIPT = /<script(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script>/g;
const ELSEWHERE = /(?:\bsrc|\bhref)\s*=\s*["'](?:https?:)?\/\/|url\(\s*["']?(?:https?:)?\/\//i;

/** The text of each inline script of `html`, as the browser hashes it. */
export function inlineScripts(html) {
	return [...html.matchAll(INLINE_SCRIPT)].map((match) => match[1]);
}

/** The CSP source that lets the inline script `text` run. */
export function scriptHash(text) {
	return `'sha256-${createHash('sha256').update(text, 'utf8').digest('base64')}'`;
}

/** What in the built file `name` (its `text`) the policy refuses, one sentence each. */
export function pageProblems(name, text) {
	const problems = [];
	if (name.endsWith('.html')) {
		if (/\son[a-z]+\s*=\s*["']/i.test(text)) problems.push(`${name} has an inline event handler`);
		if (/\bhref\s*=\s*["']\s*javascript:/i.test(text)) problems.push(`${name} has a javascript: link`);
		const tags = text.match(/<(?:script|link)\b[^>]*>/gi) || [];
		for (const tag of tags) {
			if (ELSEWHERE.test(tag)) problems.push(`${name} loads from another website: ${tag.slice(0, 120)}`);
		}
	}
	if (name.endsWith('.css') && ELSEWHERE.test(text)) problems.push(`${name} loads a font or image from another website`);
	return problems;
}

/** The billing service's origin, or '' when the build names none; an address that is not one stops the build. */
export function billingOrigin(env, local) {
	const named = (env.BILLING_SERVICE_URL || env.VITE_BILLING_SERVICE_URL || '').trim();
	if (!named) return '';
	const url = new URL(named);
	if (url.protocol !== 'https:' && !(local && url.protocol === 'http:')) {
		throw new Error(`the billing service ${named} is not an https address`);
	}
	return url.origin;
}

/** `policy` (the committed one) completed with the script `hashes`, the `billing` origin and, in a `local` build, localhost. */
export function completedPolicy(policy, { hashes, billing, local }) {
	const extra = (name) => [...(name === 'connect-src' && billing ? [billing] : []), ...(local ? LOCAL_HOSTS : [])];
	return policy
		.split(';')
		.filter((directive) => !(local && directive.trim() === 'upgrade-insecure-requests')) // http on this machine
		.map((directive) => {
			const [name] = directive.trim().split(' ');
			if (name === 'script-src') return [directive.trim(), ...hashes].join(' ');
			if (name === 'connect-src' || name === 'img-src') return [directive.trim(), ...extra(name)].join(' ');
			return directive;
		})
		.join(';');
}

/** `assets` (the .ic-assets.json5 text) with its one policy completed by `complete`. */
export function withPolicy(assets, complete) {
	const found = [...assets.matchAll(/"Content-Security-Policy": "([^"]+)"/g)];
	if (found.length !== 1) throw new Error(`expected one Content-Security-Policy, found ${found.length}`);
	return assets.replace(found[0][1], complete(found[0][1]));
}

function files(dir) {
	return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
		const path = join(dir, entry.name);
		return entry.isDirectory() ? files(path) : [path];
	});
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const frontendDir = join(dirname(fileURLToPath(import.meta.url)), '..');
	dotenv.config({ path: join(frontendDir, '../../.env') });
	const env = loadEnv('production', frontendDir, ['VITE_', 'BILLING_', 'MARKETPLACE_']);
	const local = env.MARKETPLACE_BUILD_VARIANT === 'test';
	const distDir = join(frontendDir, 'dist');
	const built = files(distDir).filter((path) => /\.(html|css)$/.test(path));
	const problems = built.flatMap((path) => pageProblems(path.slice(distDir.length + 1), readFileSync(path, 'utf8')));
	if (problems.length) {
		console.error(`write-csp: the page holds what its policy refuses:\n  ${problems.join('\n  ')}`);
		process.exit(1);
	}
	const hashes = [
		...new Set(built.filter((p) => p.endsWith('.html')).flatMap((p) => inlineScripts(readFileSync(p, 'utf8')).map(scriptHash)))
	].sort();
	const billing = billingOrigin(env, local);
	const file = join(distDir, '.ic-assets.json5');
	writeFileSync(file, withPolicy(readFileSync(file, 'utf8'), (policy) => completedPolicy(policy, { hashes, billing, local })));
	console.log(
		`dist/.ic-assets.json5: ${hashes.length} inline script hashes${billing ? `, billing ${billing}` : ''}${local ? ', localhost (local build)' : ''}`
	);
}
