/**
 * The code editor (Monaco) as this website builds and serves it: no page loads code from another site.
 * It is over 3 MB, so import this module through `loadMonaco` (`load-monaco.ts`), never statically.
 * Codices are Python and JSON: those are the languages it colours.
 */
import 'monaco-editor/esm/vs/editor/edcore.main.js';
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution.js';
import 'monaco-editor/esm/vs/language/json/monaco.contribution.js';
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker';
import JsonWorker from 'monaco-editor/esm/vs/language/json/json.worker.js?worker';

self.MonacoEnvironment = {
	getWorker: (_id: string, label: string) => (label === 'json' ? new JsonWorker() : new EditorWorker()),
};

export * from 'monaco-editor/esm/vs/editor/editor.api.js';
