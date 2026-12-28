// A journey filmed as scenes: how each one ended, its recordings uncut, and the spans of them the short video shows.
import { existsSync, mkdirSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import {
	expect,
	test,
	type Browser,
	type Locator,
	type Page,
	type Request
} from '@playwright/test';
import { missing, placeOf, type Target } from './target';

const SIZE = { width: 1280, height: 800 };
const READ_S = 3;
const WAIT_S = 5;
const LOAD_S = 10;
const REST_S = 1;
const RING_S = 0.8;
const EMAIL = '[\\w.+-]+@(?:[\\w-]+\\.)+[a-z]{2,}';

interface Span {
	video: string;
	text: string;
	from: number;
	to: number;
	speed: number;
	failed?: boolean;
	/** Seconds of the visit before this span that no span shows. */
	skipped?: number;
}

interface Scene {
	name: string;
	status: 'pass' | 'fail' | 'not run';
	reason?: string;
	error?: string;
	started?: string;
	ended?: string;
	/** How long each of its recordings lasted, in seconds, by the clock. */
	lengths?: Record<string, number>;
	/** The browser's address in each of its recordings, from each second it changed. */
	urls?: Record<string, { at: number; url: string }[]>;
	spans: Span[];
}

export type Say = (text: string) => Promise<void>;

/** In every page, before its own scripts: covers what `pattern` matches in its text, and dots it in its fields. */
function mask(pattern: string) {
	const secret = new RegExp(pattern, 'gi');
	const sheet = new CSSStyleSheet();
	sheet.replaceSync(`::highlight(masked) { color: transparent; background-color: #475569 }
		*, *::before, *::after { animation-duration: 1ms !important; animation-iteration-count: 1 !important;
			transition-duration: 1ms !important; transition-delay: 0s !important }`);
	const masked = new Highlight();
	CSS.highlights.set('masked', masked);
	const cover = (root: Node) => {
		const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
		for (let at: Node | null = root; at; at = texts.nextNode())
			for (const found of (at.nodeValue ?? '').matchAll(secret)) {
				const range = new Range();
				range.setStart(at, found.index);
				range.setEnd(at, found.index + found[0].length);
				masked.add(range);
			}
	};
	new MutationObserver((changes) => {
		for (const { target, addedNodes } of changes) [target, ...addedNodes].forEach(cover);
	}).observe(document, { subtree: true, childList: true, characterData: true });
	const read = new WeakMap<Element, { value: string; hide: boolean }>();
	const fields = () => {
		if (!document.adoptedStyleSheets.includes(sheet)) document.adoptedStyleSheets.push(sheet);
		for (const field of document.querySelectorAll<HTMLInputElement>('input, textarea')) {
			const { value } = field;
			if (read.get(field)?.value !== value)
				read.set(field, { value, hide: value.search(secret) >= 0 });
			if (read.get(field)!.hide)
				field.style.setProperty('-webkit-text-security', 'disc', 'important');
		}
		requestAnimationFrame(fields);
	};
	fields();
}

/** In a page: whether a picture, a text that fades in or a part behind a spinner is still to come. */
function loading() {
	const spinner =
		'.animate-spin, [class*="spinner"], [class*="skeleton"], [class*="loading"], [aria-busy="true"]';
	return (
		document.readyState !== 'complete' ||
		document.getAnimations().some((fade) => fade.playState === 'running') ||
		[...document.images].some((image) => image.loading !== 'lazy' && !image.complete) ||
		[...document.querySelectorAll(spinner)].some((part) => part.checkVisibility())
	);
}

/** In a page: a name for what it shows. */
function title() {
	const titles = [...document.querySelectorAll('h1, h2')].filter((it) => it.checkVisibility());
	return `${location.pathname} ${titles.map((it) => it.textContent).join()}`;
}

/** In a page: what scrolls most of it, when more than a few lines are below. */
function longest() {
	const root = document.scrollingElement!;
	return [root, ...document.querySelectorAll('*')]
		.filter((part) => part.clientHeight > 300 && part.clientWidth > 300)
		.filter((part) => part.scrollHeight - part.clientHeight > 40)
		.filter((part) => part === root || /auto|scroll/.test(getComputedStyle(part).overflowY))
		.sort((a, b) => b.clientHeight * b.clientWidth - a.clientHeight * a.clientWidth)[0];
}

/** In a page: shows `part` from its top to its end. A timer moves it: each frame drawn sooner makes the film longer. */
async function toTheEnd(part: Element) {
	const end = part.scrollHeight - part.clientHeight;
	for (const [from, to, ms] of [
		[part.scrollTop, 0, Math.min(500, part.scrollTop)],
		[0, end, Math.min(6000, end * 2)]
	])
		for (let start = performance.now(), done = 0; done < 1; ) {
			await new Promise((next) => setTimeout(next, 40));
			done = Math.min(1, (performance.now() - start) / (ms || 1));
			part.scrollTo({ top: from + (to - from) * done, behavior: 'instant' });
		}
}

/** In a page: brings `part` to the middle, unless a click in its own middle already reaches it. */
function reachable(part: Element) {
	const { x, y, width, height } = part.getBoundingClientRect();
	if (!part.contains(document.elementFromPoint(x + width / 2, y + height / 2)))
		part.scrollIntoView({ block: 'center', behavior: 'instant' });
}

function ring({ x, y, ms }: { x: number; y: number; ms: number }) {
	const mark = document.createElement('div');
	mark.popover = 'manual';
	mark.style.cssText = `inset: auto; left: ${x - 30}px; top: ${y - 30}px; width: 60px; height: 60px;
		box-sizing: border-box; margin: 0; padding: 0; border: 6px solid #f97316; border-radius: 50%;
		background: #f9731640; pointer-events: none`;
	document.documentElement.append(mark);
	mark.showPopover();
	setTimeout(() => mark.remove(), ms);
}

const beforeClick = new WeakMap<Page, (what: Locator) => Promise<void>>();
let watched = false;

/** From now on, each click in a page of `beforeClick` is announced to it first, whoever's code clicks. */
function watchClicks(any: Locator) {
	if (watched) return;
	watched = true;
	const kind = Object.getPrototypeOf(any);
	for (const name of ['click', 'check', 'selectOption']) {
		const act = kind[name];
		kind[name] = async function (this: Locator, ...given: unknown[]) {
			await beforeClick.get(this.page())?.(this);
			return act.apply(this, given);
		};
	}
}

/** Waits until a person can read `what` in the picture: it is there, has faded in, and is scrolled to. */
export async function onScreen(what: Locator, message: string, timeout = 120_000) {
	await expect(what, message).toBeVisible({ timeout });
	const opacity = (element: Element) => {
		let seen = 1;
		for (let at: Element | null = element; at; at = at.parentElement)
			seen *= Number(getComputedStyle(at).opacity);
		return seen;
	};
	await expect.poll(() => what.evaluate(opacity), { message, timeout }).toBeGreaterThan(0.5);
	await expect(async () => {
		await what.scrollIntoViewIfNeeded({ timeout: 5_000 });
		await expect(what, message).toBeInViewport({ timeout: 5_000 });
	}).toPass({ timeout });
}

/** What `asked` answers, or nothing when it fails or takes too long: a page that is not drawn may never answer. */
const within = <T>(seconds: number, asked: Promise<T>): Promise<T | undefined> =>
	Promise.race([asked.catch(() => undefined), sleep(seconds * 1000, undefined, { ref: false })]);

export class Film {
	readonly scenes: Scene[];
	private readonly secrets: string[];
	private current?: Scene;
	private filmed = 0;
	private readonly scrolled = new Set<string>();
	private step = '';
	private readonly seen: Record<string, string> = {};

	constructor(
		private readonly browser: Browser,
		private readonly target: Target,
		private readonly order: string[]
	) {
		const { out, scenes: chosen = order } = target;
		const unknown = chosen.filter((words) => !order.some((name) => name.startsWith(words)));
		if (unknown.length) throw new Error(`no scene is called ${unknown.join(', ')}`);
		if (existsSync(join(out, 'journey.json'))) throw new Error(`${out} already holds a take`);
		this.secrets = target.invitation_code ? [target.invitation_code] : [];
		const reason = 'the run stopped before this scene';
		this.scenes = order
			.filter((name) => chosen.some((words) => name.startsWith(words)))
			.map((name) => ({ name, status: 'not run', reason, spans: [] }));
		mkdirSync(join(out, 'recordings'), { recursive: true });
		this.save();
	}

	hide(secret: string) {
		this.secrets.push(secret);
	}

	private get pattern() {
		return [...this.secrets.map((s) => s.replace(/[^\w]/g, '\\$&')), EMAIL].join('|');
	}

	/** A scene checked that `what` runs `version`: the video vouches for these versions and no others. */
	saw(what: string, version: string) {
		this.seen[what] = version;
	}

	private save() {
		const place = placeOf(this.target);
		const film = { place, seen: this.seen, order: this.order, scenes: this.scenes };
		writeFileSync(join(this.target.out, 'journey.json'), JSON.stringify(film, null, 1));
	}

	/** What the sitting has to answer for: its failed scenes, or that it filmed none. */
	get problems(): string[] {
		if (this.scenes.every((s) => s.status === 'not run')) return ['no scene ran'];
		const failed = this.scenes.filter((s) => s.status === 'fail');
		return failed.map((s) => `${s.name}: ${s.reason}`);
	}

	async scene(
		name: string,
		{ needs, after = [], instead = [] }: { needs: string[]; after?: string[]; instead?: string[] },
		run: () => Promise<void>
	) {
		const scene = this.scenes.find((s) => s.name === name);
		if (!scene) return;
		const apart = after.some((earlier) => !this.scenes.some((s) => s.name === earlier));
		const lacking = missing(this.target, apart ? [...needs, ...instead] : needs);
		const stopped = this.scenes.find((s) => after.includes(s.name) && s.status !== 'pass');
		if (lacking.length) scene.reason = `not given: ${lacking.join(', ')}`;
		else if (stopped) scene.reason = `it needs "${stopped.name}", which did not pass`;
		else {
			this.current = scene;
			this.step = '';
			Object.assign(scene, { status: 'fail', reason: 'the run stopped during this scene' });
			scene.started = new Date().toISOString();
			this.save();
			const soft = test.info().errors.length;
			try {
				await test.step(name, run);
				const [error] = test.info().errors.slice(soft);
				if (error) throw error;
				Object.assign(scene, { status: 'pass', reason: undefined });
			} catch (error) {
				this.explain(scene, error);
			}
			scene.ended = new Date().toISOString();
		}
		this.save();
		console.log(`[${scene.status}] ${name}${scene.reason ? `: ${scene.reason}` : ''}`);
	}

	private explain(scene: Scene, error: unknown) {
		scene.error = String((error as Error)?.message ?? error)
			.replace(/\u001b\[\d+m/g, '')
			.replace(new RegExp(this.pattern, 'gi'), '•••')
			.replace(/^Error: /, '')
			.slice(0, 2000);
		const words = scene.error.split(
			/\s*\b(?:expect|(?:locator|page|frame\w*|browser\w*)\.\w+)[(:]/
		)[0];
		const plain = words.replace(/\s+/g, ' ').trim().slice(0, 200);
		const ended = /^\s*expect\b/.test(scene.error)
			? 'a check failed at'
			: 'this step did not finish';
		const step = `${ended}: ${this.step || scene.name}`;
		const positive = plain !== scene.error && !/\b(not|no)\b/.test(plain);
		scene.reason = plain ? (positive ? `this did not hold: ${plain}` : plain) : step;
	}

	/** Films one person's visit. The short video starts at the first `say`; the uncut recording has all of it. */
	async visit(run: (page: Page, say: Say) => Promise<void>, minutes = 6) {
		const scene = this.current!;
		const dir = join(this.target.out, 'recordings');
		const number = String(++this.filmed).padStart(2, '0');
		const video = `${number}-${scene.name.toLowerCase().replace(/\W+/g, '-')}.webm`;
		const context = await this.browser.newContext({
			viewport: SIZE,
			locale: 'en-US',
			reducedMotion: 'reduce',
			recordVideo: { dir, size: SIZE }
		});
		context.setDefaultTimeout(60_000);
		await context.addInitScript(mask, this.pattern);
		const page = await context.newPage();
		const start = Date.now();
		const now = () => (Date.now() - start) / 1000;
		const urls = ((scene.urls ??= {})[`recordings/${video}`] = [] as { at: number; url: string }[]);
		const asked = new Map<Request, number>();
		let changed = true;
		page.on('framenavigated', (frame) => {
			changed = true;
			if (frame === page.mainFrame()) urls.push({ at: now(), url: frame.url() });
		});
		page.on('request', (request) => {
			changed = true;
			asked.set(request, now());
		});
		for (const over of ['requestfinished', 'requestfailed'] as const)
			page.on(over as 'requestfinished', (request) => void asked.delete(request));

		let shown = 0;
		const show = (text: string, from: number, to: number, speed: number, failed?: true) => {
			const skipped = from - shown > 1 ? from - shown : undefined;
			scene.spans.push({ video: `recordings/${video}`, text, from, to, speed, failed, skipped });
			shown = to;
		};
		let caption: { text: string; from: number } | undefined;
		/** What has to be seen at its own speed, as [from, to]; only a longer wait between two of them runs faster. */
		let acts: [number, number][] = [];
		const act = async (run: () => Promise<unknown>) => {
			const from = now();
			await run().finally(() => acts.push([from, now()]));
		};
		const cut = (to = now(), failed?: true) => {
			const seen = acts.filter(([from]) => from < to);
			acts = acts
				.filter(([, until]) => until > to)
				.map(([from, until]) => [Math.max(from, to), until]);
			if (!caption) return;
			const { text } = caption;
			let [from, at] = [caption.from, caption.from];
			for (const [next, until] of [...seen, [to, to]]) {
				const wait = next - at;
				if (wait > WAIT_S) {
					if (at > from) show(text, from, at, 1, failed);
					show(text, at, next, wait / WAIT_S, failed);
					from = next;
				}
				at = Math.min(until, to);
			}
			if (to > from) show(text, from, to, 1, failed);
			caption = undefined;
		};
		const unready = async () => {
			if ([...asked.values()].some((at) => at > now() - LOAD_S)) return true;
			const frames = page.frames().map((frame) => within(2, frame.evaluate(loading)));
			return (await Promise.all(frames)).some((is) => is !== false);
		};
		const rest = async () => {
			if (!changed) return;
			for (let calm = 0, until = now() + LOAD_S; calm < 5 && now() < until; await sleep(100))
				calm = (await unready()) ? 0 : calm + 1;
			changed = false;
			await act(() => page.waitForTimeout(REST_S * 1000));
		};
		const scroll = async () => {
			for (const frame of page.frames()) {
				const name = await within(2, frame.evaluate(title));
				if (!name || this.scrolled.has(name)) continue;
				const part = (await within(2, frame.evaluateHandle(longest)))?.asElement();
				if (!part) continue;
				this.scrolled.add(name);
				await within(LOAD_S, part.evaluate(toTheEnd));
				await page.waitForTimeout(REST_S * 1000);
			}
		};
		let opened = { name: '', at: 0 };
		let over = false;
		const watch = async () => {
			for (; !over; await sleep(200)) {
				const at = now();
				const frames = page.frames().map((frame) => within(2, frame.evaluate(title)));
				const names = await Promise.all(frames);
				const name = names.join('\n');
				if (!names.includes(undefined) && name !== opened.name) opened = { name, at };
			}
		};
		/** A caption starts where its page appeared, or else, on the page of the caption before, where it is said. */
		let read = 0;
		const say: Say = async (text) => {
			this.step = text;
			const said = now();
			await rest();
			const appeared = opened.at > read && said - opened.at < LOAD_S;
			const from = !caption ? now() : appeared ? opened.at : said;
			cut(from);
			caption = { text, from };
			await act(async () => {
				await page.waitForTimeout(READ_S * 1000);
				await scroll();
			});
			read = now();
		};
		void watch();
		const [goto, reload] = [page.goto.bind(page), page.reload.bind(page)];
		const leave = async () => void (urls.length && (await rest()));
		page.goto = (...given) => leave().then(() => goto(...given));
		page.reload = (...given) => leave().then(() => reload(...given));
		watchClicks(page.locator('html'));
		beforeClick.set(page, async (what) => {
			await rest();
			await what.scrollIntoViewIfNeeded({ timeout: 5_000 }).catch(() => {});
			await what.evaluate(reachable, undefined, { timeout: 5_000 }).catch(() => {});
			const box = await what.boundingBox({ timeout: 5_000 }).catch(() => null);
			changed = true;
			if (!box) return;
			const at = { x: box.x + box.width / 2, y: box.y + box.height / 2, ms: RING_S * 1500 };
			await act(async () => {
				await page.evaluate(ring, at).catch(() => {});
				await page.waitForTimeout(RING_S * 1000);
			});
		});
		let timer: NodeJS.Timeout | undefined;
		const late = new Promise((_, reject) => {
			const error = new Error(`it took more than ${minutes} minutes`);
			timer = setTimeout(() => reject(error), minutes * 60_000);
		});
		try {
			await Promise.race([run(page, say).then(rest), late]);
			cut();
		} catch (error) {
			const text = caption?.text ?? scene.name;
			cut(now(), true);
			const from = now();
			await sleep(READ_S * 1000);
			show(text, from, now(), 1, true);
			throw error;
		} finally {
			clearTimeout(timer);
			over = true;
			scene.lengths = { ...scene.lengths, [`recordings/${video}`]: now() };
			await context.close().catch(() => {});
			const made = await page.video()!.path();
			if (existsSync(made)) renameSync(made, join(dir, video));
		}
	}
}
