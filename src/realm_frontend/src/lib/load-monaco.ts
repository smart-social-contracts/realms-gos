import type * as Monaco from 'monaco-editor';

/** The code editor, fetched from this website when a page first shows code. */
export const loadMonaco = (): Promise<typeof Monaco> => import('./monaco');
