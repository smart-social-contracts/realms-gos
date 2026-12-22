// The svelte-check ratchet: fails when svelte-check finds more errors than svelte-check-baseline.json allows.
// The tree has errors from before svelte-check ran in CI; this keeps new ones out while the old ones are fixed.
// Run from src/realm_frontend after `npx svelte-kit sync`: npm run check:ratchet
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

const baselineFile = new URL('../svelte-check-baseline.json', import.meta.url);
const allowed = JSON.parse(readFileSync(baselineFile, 'utf8')).errors;

const run = spawnSync('npx', ['svelte-check', '--tsconfig', './tsconfig.json', '--output', 'machine'], {
	encoding: 'utf8',
	maxBuffer: 64 * 1024 * 1024
});
const lines = (run.stdout ?? '').split('\n');
// Machine output ends with: <time> COMPLETED <n> FILES <n> ERRORS <n> WARNINGS <n> FILES_WITH_PROBLEMS
const summary = lines.map((line) => line.match(/ COMPLETED \d+ FILES (\d+) ERRORS /)).find(Boolean);
if (!summary) {
	console.error(run.stdout, run.stderr);
	console.error('svelte-check did not finish (no COMPLETED line)');
	process.exit(2);
}
const errors = Number(summary[1]);

if (errors > allowed) {
	for (const line of lines) {
		if (line.split(' ')[1] === 'ERROR') console.log(line);
	}
	console.error(`svelte-check: ${errors} errors, more than the ${allowed} of svelte-check-baseline.json. Fix the new ones.`);
	process.exit(1);
}
console.log(`svelte-check: ${errors} errors, baseline ${allowed}.`);
if (errors < allowed) {
	console.log(`Fewer than the baseline: set "errors" to ${errors} in svelte-check-baseline.json, in this change.`);
}
