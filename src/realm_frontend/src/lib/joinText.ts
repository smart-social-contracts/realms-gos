// What people read and accept before they join: the realm's own join screen, which its host can change without a release
// (api/join_screen.py). None is in the code.
import { must, read } from '$lib/realm';

export interface Run {
	text: string;
	bold?: boolean;
	href?: string;
}

export type Block =
	| { kind: 'title' | 'heading' | 'button'; text: string }
	| { kind: 'text' | 'box'; runs: Run[] };

export interface JoinText {
	blocks: Block[];
}

/** The text, null when the realm has none. Throws when the realm does not answer, or not in time. */
export async function readJoinText(timeoutMs = 15_000): Promise<JoinText | null> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<never>((_, reject) => {
		timer = setTimeout(() => reject(new Error('no answer in time')), timeoutMs);
	});
	try {
		const { blocks } = await Promise.race([must(read('join_screen')), late]);
		return blocks.length ? { blocks } : null;
	} finally {
		clearTimeout(timer);
	}
}

/** The words of the text's block of this kind, '' when it has none. */
export const wordsOf = (text: JoinText | null | undefined, kind: 'title' | 'button'): string =>
	(text?.blocks.find((block) => block.kind === kind) as { text: string } | undefined)?.text ?? '';
