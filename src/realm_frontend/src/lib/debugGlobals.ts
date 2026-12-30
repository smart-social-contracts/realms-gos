/**
 * The realm's actors on ``window``, for the browser console: in a test build only. A release build puts none there,
 * so no script on the page gets an actor that calls the realm as the member.
 */
export function exposeDebugActors(actors: Record<string, unknown>, testBuild: boolean = __REALMS_TEST_BUILD__): void {
	if (!testBuild || typeof window === 'undefined') return;
	Object.assign(window, actors);
	console.log('🔍 Debug: backend available as window.__debug_backend');
}
