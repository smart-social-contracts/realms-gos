// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

const ctor = vi.fn();
const destroyed = vi.fn();

vi.mock('./extension-bridge-host', () => ({
	SandboxBridgeService: class {
		ready = Promise.resolve();
		constructor(_iframe: unknown, deps: { callAsync?: unknown; callSync?: unknown }) {
			ctor(deps);
		}
		destroy() {
			destroyed();
		}
	},
}));

vi.mock('./realm', () => ({ read: vi.fn(), must: vi.fn() }));

import { LEFT_ITS_PAGE, mountSandboxedExtension } from './extension-loader';

const hostState = () => ({
	principal: '',
	locale: 'en',
	theme: 'light',
	realmInfo: { name: 't', welcomeMessage: '', manifesto: '', isQuarter: false, parentRealmCanisterId: '' },
	cssVariables: {},
});

async function mounted(onHandshakeFailed = vi.fn()) {
	const container = document.createElement('div');
	document.body.appendChild(container);
	const mount = await mountSandboxedExtension('hello_sandboxed', '1.0.0', container, {
		manifest: { capabilities: ['notify'] },
		callSync: vi.fn(),
		callAsync: vi.fn(),
		navigate: vi.fn(async () => {}),
		getHostState: hostState,
		subscribeHostState: () => () => {},
		onHandshakeFailed,
	});
	const iframe = container.querySelector('iframe')!;
	const load = () => iframe.dispatchEvent(new Event('load'));
	return { container, mount, iframe, load, onHandshakeFailed };
}

describe('mountSandboxedExtension', () => {
	afterEach(() => {
		ctor.mockClear();
		destroyed.mockClear();
		document.body.replaceChildren();
	});

	it('keeps the bridge it bound for the page on the frame\'s first load', async () => {
		const { mount, load, iframe, onHandshakeFailed } = await mounted();
		load();
		expect(ctor).toHaveBeenCalledTimes(1);
		expect(destroyed).not.toHaveBeenCalled();
		expect(iframe.isConnected).toBe(true);
		expect(onHandshakeFailed).not.toHaveBeenCalled();
		mount.unmount();
	});

	it('ends the extension when the frame loads again, before its handshake, and binds no new bridge', async () => {
		const { mount, load, container, onHandshakeFailed } = await mounted();
		const ready = expect(mount.ready).rejects.toThrow(LEFT_ITS_PAGE);
		load();
		load(); // the page navigated or reloaded itself
		await ready;
		expect(ctor).toHaveBeenCalledTimes(1);
		expect(destroyed).toHaveBeenCalledTimes(1);
		expect(container.querySelector('iframe')).toBeNull();
		expect(onHandshakeFailed).toHaveBeenCalledWith(LEFT_ITS_PAGE);
		load(); // a load after the end changes nothing
		expect(ctor).toHaveBeenCalledTimes(1);
		expect(onHandshakeFailed).toHaveBeenCalledTimes(1);
	});

	it('ends the extension when the frame loads again after its handshake', async () => {
		const { mount, load, container, onHandshakeFailed } = await mounted();
		ctor.mock.calls[0][0].onHandshakeComplete();
		await mount.ready;
		load();
		load();
		expect(ctor).toHaveBeenCalledTimes(1);
		expect(container.querySelector('iframe')).toBeNull();
		expect(onHandshakeFailed).toHaveBeenCalledWith(LEFT_ITS_PAGE);
	});

	it('passes callAsync into the sandbox bridge', async () => {
		const callAsync = vi.fn();
		const callSync = vi.fn();
		const container = document.createElement('div');
		document.body.appendChild(container);

		const mounted = await mountSandboxedExtension('member_dashboard', '1.1.4', container, {
			manifest: { capabilities: ['call_extension'] },
			callSync,
			callAsync,
			navigate: vi.fn(async () => {}),
			getHostState: () => ({
				principal: '',
				locale: 'en',
				theme: 'light',
				realmInfo: {
					name: 't',
					welcomeMessage: '',
					manifesto: '',
					isQuarter: false,
					parentRealmCanisterId: '',
				},
				cssVariables: {
					'--color-primary-600': '#3b82f6',
				},
			}),
			subscribeHostState: () => () => {},
		});

		expect(ctor).toHaveBeenCalled();
		expect(ctor.mock.calls[0]?.[0].callAsync).toBe(callAsync);
		expect(ctor.mock.calls[0]?.[0].callSync).toBe(callSync);
		const iframe = container.querySelector('iframe');
		expect(iframe?.getAttribute('sandbox')).toBe('allow-scripts allow-modals');
		mounted.unmount();
	});
});
