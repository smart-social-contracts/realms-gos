import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';

// The detail pages list and link a package's files from the marketplace's own registry, at the namespace of the
// version on offer, show each file path with its invisible and control characters written out, and link a listing's
// report only when it is an https address.

const page = (route: string) =>
  readFileSync(new URL(`../routes/${route}/[id]/+page.svelte`, import.meta.url), 'utf8');

describe('detail pages', () => {
  for (const [route, kind] of [['extensions', 'ext'], ['codices', 'codex'], ['assistants', 'assistant']]) {
    it(`${route}: files come from packageLocation("${kind}", item), not from the listing's own fields`, () => {
      const source = page(route);
      assert.ok(source.includes(`packageLocation("${kind}", item)`), route);
      assert.ok(!source.includes('item.file_registry_canister_id'), route);
      assert.ok(!source.includes('item.file_registry_namespace'), route);
    });
  }

  for (const route of ['extensions', 'codices', 'assistants']) {
    it(`${route}: file paths are shown with visiblePath`, () => {
      const source = page(route);
      assert.ok(source.includes('<code>{visiblePath(f.path)}</code>'), route);
      assert.ok(!source.includes('<code>{f.path}</code>'), route);
    });
  }

  it('admin review: file paths are shown with visiblePath', () => {
    const source = readFileSync(new URL('../routes/(account)/admin/+page.svelte', import.meta.url), 'utf8');
    assert.ok(source.includes('<code>{visiblePath(f.path)}</code>'));
    assert.ok(!source.includes('<code>{f.path}</code>'));
  });

  it("assistants: the report link is the listing's address only when it is https", () => {
    const source = page('assistants');
    assert.ok(!source.includes('href={item.eval_report_url}'));
    assert.ok(source.includes('href={httpsUrl(item.eval_report_url)}'));
  });
});
