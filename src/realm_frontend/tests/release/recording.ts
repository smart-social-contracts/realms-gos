// A journey filmed as scenes: how each one ended, its recordings uncut, and the spans of them the short video shows.
import { mkdirSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { test, type Browser, type Page } from '@playwright/test';
import { missing, type Target } from './target';

const SIZE = { width: 1280, height: 800 };
/** A caption holds the picture this long; what is done under it then takes WAIT_S of the video at most. */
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
}

export interface Scene {
	name: string;
	status: 'pass' | 'fail' | 'not run';
	reason?: string;
	started?: string;
	ended?: string;
	spans: Span[];
}

export type Say = (text: string) => Promise<void>;

/** In every page, before its own scripts: covers what `pattern` matches in its text, and dots it in its fields. */
function mask(pattern: string) {
	const secret = new RegExp(pattern, 'gi');
	const sheet = new CSSStyleSheet();
	sheet.replaceSync('::highlight(masked){color:transparent;background-color:#475569}');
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

export class Film {
	readonly scenes: Scene[];
	private readonly secrets: string[];
	private current?: Scene;
	private filmed = 0;

	constructor(
		private readonly browser: Browser,
		private readonly target: Target,
		names: string[]
	) {
		this.secrets = target.invitation_code ? [target.invitation_code] : [];
		const reason = 'the run stopped before this scene';
		this.scenes = names.map((name) => ({ name, status: 'not run', reason, spans: [] }));
		mkdirSync(join(target.out, 'recordings'), { recursive: true });
		this.save();
	}

	/** Never shows or writes `secret` from here on. */
	hide(secret: string) {
		this.secrets.push(secret);
	}

	private get pattern() {
		return [...this.secrets.map((s) => s.replace(/[^\w]/g, '\\$&')), EMAIL].join('|');
	}

	private save() {
		const film = JSON.stringify({ scenes: this.scenes }, null, 1);
		writeFileSync(join(this.target.out, 'journey.json'), film);
	}

	/**
	 * Runs one scene and keeps how it ended; it never throws. It is not run when the target lacks one of its `needs`, or
	 * when a scene it comes `after` did not pass.
	 */
	async scene(
		name: string,
		{ needs, after = [] }: { needs: string[]; after?: string[] },
		run: () => Promise<void>
	) {
		const scene = this.scenes.find((s) => s.name === name)!;
		const lacking = missing(this.target, needs);
		const stopped = this.scenes.find((s) => after.includes(s.name) && s.status !== 'pass');
		if (lacking.length) scene.reason = `not given: ${lacking.join(', ')}`;
		else if (stopped) scene.reason = `it needs "${stopped.name}", which did not pass`;
		else {
			this.current = scene;
			Object.assign(scene, { status: 'fail', reason: 'the run stopped during this scene' });
			scene.started = new Date().toISOString();
			this.save();
			const soft = test.info().errors.length;
			try {
				await test.step(name, run);
				const [error] = test.info().errors.slice(soft);
				if (error) throw new Error(error.message);
				Object.assign(scene, { status: 'pass', reason: undefined });
			} catch (error) {
				scene.reason = this.redact(error);
			}
			scene.ended = new Date().toISOString();
		}
		this.save();
		console.log(`[${scene.status}] ${name}${scene.reason ? `: ${scene.reason}` : ''}`);
	}

	private redact(error: unknown): string {
		return String((error as Error).message ?? error)
			.replace(/\u001b\[\d+m/g, '')
			.replace(new RegExp(this.pattern, 'gi'), '•••')
			.replace(/\s+/g, ' ')
			.trim()
			.slice(0, 200);
	}

	/**
	 * Films one person's visit in a browser of their own, `minutes` long at most. What happens before the first `say` is
	 * only in the uncut recording; from then on the short video shows each caption with what is done under it.
	 */
	async visit(run: (page: Page, say: Say) => Promise<void>, minutes = 6) {
		const scene = this.current!;
		const dir = join(this.target.out, 'recordings');
		const number = String(++this.filmed).padStart(2, '0');
		const video = `${number}-${scene.name.toLowerCase().replace(/\W+/g, '-')}.webm`;
		const context = await this.browser.newContext({
			viewport: SIZE,
			recordVideo: { dir, size: SIZE }
		});
		context.setDefaultTimeout(60_000);
		await context.addInitScript(mask, this.pattern);
		const page = await context.newPage();
		const start = Date.now();
		const now = () => (Date.now() - start) / 1000;
		const show = (text: string, from: number, to: number, speed: number, failed?: true) =>
			scene.spans.push({ video: `recordings/${video}`, text, from, to, speed, failed });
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
			await context.close();
			renameSync(await page.video()!.path(), join(dir, video));
		}
	}
}
