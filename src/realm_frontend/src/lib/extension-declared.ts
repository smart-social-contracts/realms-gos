/**
 * An extension inside the realm page reaches the realm through the operations its manifest declares, and no others:
 * the `read` / `run` of its context, its `backend`, and the host helpers that call operations for it (its member's
 * notifications, the realm's key helpers). The rule of the GGG: an extension acts for a member only through the
 * operations its manifest declares.
 */
import { quarter, type Reply } from '$lib/realm';

/** The calls of extension `id`, limited to the operations in `declared`. */
export function declaredCalls(id: string, declared: ReadonlySet<string>) {
	const refusal = (name: string) => `${id} does not declare the operation ${name} in its manifest`;
	return {
		refusal,
		/** `read` or `run` of an operation: an undeclared one answers `{ ok: false }` and reaches nothing. */
		operation:
			(read: boolean) =>
			async (name: string, args: Record<string, unknown> = {}): Promise<Reply> =>
				!declared.has(name)
					? { ok: false, error: refusal(name) }
					: read
						? quarter.read(name, args)
						: quarter.run(name, args),
		/** `use`, once every operation in `names` is declared; until then it throws, naming the first one missing. */
		declaring:
			<A extends unknown[], R>(names: string[], use: (...args: A) => Promise<R>) =>
			async (...args: A): Promise<R> => {
				const missing = names.find((name) => !declared.has(name));
				if (missing) throw new Error(refusal(missing));
				return use(...args);
			}
	};
}
