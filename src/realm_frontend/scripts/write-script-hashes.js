#!/usr/bin/env node
/**
 * postbuild: the realm page runs its own scripts and no others. dist/.ic-assets.json5's script-src and script-src-elem
 * name 'self' and the sha256 of each inline script the built pages hold (app.html's own and SvelteKit's start script),
 * instead of 'unsafe-inline' and 'unsafe-eval': no page has an inline handler, and nothing in the page runs a string as
 * code. In-page extensions are modules under /ext/, which 'self' covers. A link to javascript:, an inline handler or a
 * script tag that reaches the page by any other way does not run.
 *
 * The start script changes with every build, so the hashes are taken from this build's pages, after `vite build`.
 */
import { createHash } from 'crypto';
import { readFileSync, readdirSync, writeFileSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';

const INLINE_SCRIPT = /<script(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script>/g;
const DIRECTIVES = ['script-src', 'script-src-elem'];

/** The text of each inline script of `html`, as the browser hashes it. */
export function inlineScripts(html) {
	return [...html.matchAll(INLINE_SCRIPT)].map((match) => match[1]);
}

/** The CSP source that lets the inline script `text` run. */
export function scriptHash(text) {
	return `'sha256-${createHash('sha256').update(text, 'utf8').digest('base64')}'`;
}

/** `assets` (the .ic-assets.json5 text) with script-src and script-src-elem naming 'self' and `hashes`. */
export function withScriptHashes(assets, hashes) {
	let written = assets;
	for (const name of DIRECTIVES) {
		const directive = new RegExp(`${name} [^;"]*;`, 'g');
		const found = written.match(directive) || [];
		if (found.length !== 1) throw new Error(`expected one ${name} directive, found ${found.length}`);
		written = written.replace(directive, `${name} 'self' ${hashes.join(' ')};`);
	}
	return written;
}

function htmlFiles(dir) {
	return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) return htmlFiles(path);
		return entry.name.endsWith('.html') ? [path] : [];
	});
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const distDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist');
	const hashes = [
		...new Set(htmlFiles(distDir).flatMap((file) => inlineScripts(readFileSync(file, 'utf8')).map(scriptHash)))
	].sort();
	const file = join(distDir, '.ic-assets.json5');
	writeFileSync(file, withScriptHashes(readFileSync(file, 'utf8'), hashes));
	console.log(`dist/.ic-assets.json5: script-src 'self' and ${hashes.length} inline script hashes`);
}
