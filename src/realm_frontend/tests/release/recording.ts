// A journey filmed as scenes: how each one ended, its recordings uncut, and the spans of them the short video shows.
import { existsSync, mkdirSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { missing, placeOf, type Target } from './target';

const SIZE = { width: 1280, height: 800 };
const READ_S = 3;
const WAIT_S = 5;
const EMAIL = '[\\w.+-]+@(?:[\\w-]+\\.)+[a-z]{2,}';

export interface Span {
	video: string;
	text: string;
	from: number;
	to: number;
	speed: number;
	failed?: boolean;
	/** Seconds of the visit before this span that no span shows. */
	skipped?: number;
}

export interface Scene {
	name: string;
	status: 'pass' | 'fail' | 'not run';
	reason?: string;
	error?: string;
	started?: string;
	ended?: string;
	/** How long each of its recordings lasted, in seconds, by the clock. */
	lengths?: Record<string, number>;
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
	const fields = () => {
		if (!document.adoptedStyleSheets.includes(sheet)) document.adoptedStyleSheets.push(sheet);
		for (const field of document.querySelectorAll<HTMLInputElement>('input, textarea'))
			if (field.value.search(secret) >= 0)
				field.style.setProperty('-webkit-text-security', 'disc', 'important');
		requestAnimationFrame(fields);
	};
	fields();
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

export class Film {
	readonly scenes: Scene[];
	private readonly secrets: string[];
	private current?: Scene;
	private filmed = 0;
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
		let shown = 0;
		const show = (text: string, from: number, to: number, speed: number, failed?: true) => {
			const skipped = from - shown > 1 ? from - shown : undefined;
			scene.spans.push({ video: `recordings/${video}`, text, from, to, speed, failed, skipped });
			shown = to;
		};
		let caption: { text: string; from: number } | undefined;
		const cut = (failed?: true) => {
			if (!caption) return;
			const { text, from } = caption;
			const to = now();
			const read = Math.min(from + READ_S, to);
			show(text, from, read, 1, failed);
			if (to - read > 0.1) show(text, read, to, Math.max(1, (to - read) / WAIT_S), failed);
			caption = undefined;
		};
		const say: Say = async (text) => {
			cut();
			caption = { text, from: now() };
			this.step = text;
			await page.waitForTimeout(READ_S * 1000);
		};
		let timer: NodeJS.Timeout | undefined;
		const late = new Promise((_, reject) => {
			const error = new Error(`it took more than ${minutes} minutes`);
			timer = setTimeout(() => reject(error), minutes * 60_000);
		});
		try {
			await Promise.race([run(page, say), late]);
			cut();
		} catch (error) {
			const text = caption?.text ?? scene.name;
			cut(true);
			const from = now();
			await sleep(READ_S * 1000);
			show(text, from, now(), 1, true);
			throw error;
		} finally {
			clearTimeout(timer);
			scene.lengths = { ...scene.lengths, [`recordings/${video}`]: now() };
			await context.close().catch(() => {});
			const made = await page.video()!.path();
			if (existsSync(made)) renameSync(made, join(dir, video));
		}
	}
}
