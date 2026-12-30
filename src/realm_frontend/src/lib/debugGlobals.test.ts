// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { exposeDebugActors } from './debugGlobals';

const actor = { run: () => 'as the member' };

afterEach(() => {
	delete (window as any).__debug_backend;
	vi.restoreAllMocks();
});

describe('the actors on window', () => {
	it('are not there in a release build', () => {
		exposeDebugActors({ __debug_backend: actor }, false);
		expect('__debug_backend' in window).toBe(false);
	});

	it('are there in a test build, for the browser console', () => {
		vi.spyOn(console, 'log').mockImplementation(() => {});
		exposeDebugActors({ __debug_backend: actor }, true);
		expect((window as any).__debug_backend).toBe(actor);
	});
});
