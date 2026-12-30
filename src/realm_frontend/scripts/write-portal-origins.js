#!/usr/bin/env node
/**
 * postbuild: give dist/.ic-assets.json5 the frame-ancestors of the portals this build was made for
 * (src/lib/portal-origins.js), so that the portals the page's code takes a session from are the ones that may frame
 * it. It reads VITE_PORTAL_ORIGINS as the build did: from the environment, the repo's .env (vite.config.js) and this
 * folder's .env files.
 */
import { readFileSync, writeFileSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';
import dotenv from 'dotenv';
import { loadEnv } from 'vite';
import { portalOriginList } from '../src/lib/portal-origins.js';

const frontendDir = join(dirname(fileURLToPath(import.meta.url)), '..');
dotenv.config({ path: join(frontendDir, '../../.env') });

export function withFrameAncestors(assets, origins) {
	const directive = /frame-ancestors [^;"]+;/g;
	const found = assets.match(directive) || [];
	if (found.length !== 1) throw new Error(`expected one frame-ancestors directive, found ${found.length}`);
	return assets.replace(directive, `frame-ancestors 'self' ${origins.join(' ')};`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const file = join(frontendDir, 'dist', '.ic-assets.json5');
	const origins = portalOriginList(loadEnv('production', frontendDir, 'VITE_').VITE_PORTAL_ORIGINS);
	writeFileSync(file, withFrameAncestors(readFileSync(file, 'utf8'), origins));
	console.log(`dist/.ic-assets.json5: frame-ancestors 'self' ${origins.join(' ')}`);
}
