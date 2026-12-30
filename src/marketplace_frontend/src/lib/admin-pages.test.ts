import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { collectAll, reviewerAction, usersWithListings, type UserRow } from './admin-pages.ts';

function user(principal: string, extra: Partial<UserRow> = {}): UserRow {
  return {
    principal,
    display_name: '',
    is_admin: false,
    is_reviewer: false,
    is_suspended: false,
    suspended_reason: '',
    has_license: true,
    license_active: true,
    license_expires_at: 0,
    license_payment_method: 'manual',
    license_note: '',
    ...extra,
  };
}

describe('collectAll', () => {
  it('follows next_cursor until it is 0, short pages included', async () => {
    const pages = new Map<bigint, { rows: number[]; next_cursor: bigint }>([
      [0n, { rows: [1, 2], next_cursor: 7n }],
      [7n, { rows: [], next_cursor: 9n }],
      [9n, { rows: [3], next_cursor: 0n }],
    ]);
    const seen: bigint[] = [];
    const rows = await collectAll(async (cursor) => {
      seen.push(cursor);
      return pages.get(cursor)!;
    });
    assert.deepEqual(rows, [1, 2, 3]);
    assert.deepEqual(seen, [0n, 7n, 9n]);
  });

  it('says so when a list does not end', async () => {
    await assert.rejects(collectAll(async () => ({ rows: [1], next_cursor: 1n }), 5), /did not end after 5 pages/);
  });
});

describe('usersWithListings', () => {
  it('counts what each user owns and adds owners the users pages do not list', () => {
    const users = [user('dev-1', { display_name: 'Zed' }), user('admin-1', { is_admin: true }), user('dev-2')];
    const listings = [
      { item_kind: 'ext', developer: 'dev-1' },
      { item_kind: 'ext', developer: 'dev-1' },
      { item_kind: 'codex', developer: 'dev-1' },
      { item_kind: 'assistant', developer: 'owner-only' },
    ];
    const out = usersWithListings(users, listings);
    assert.deepEqual(
      out.map((u) => [u.principal, u.extensions_count, u.codices_count, u.assistants_count]),
      [
        ['admin-1', 0, 0, 0],
        ['dev-1', 2, 1, 0],
        ['dev-2', 0, 0, 0],
        ['owner-only', 0, 0, 1],
      ],
    );
    const ownerOnly = out.find((u) => u.principal === 'owner-only')!;
    assert.equal(ownerOnly.has_license, false);
  });

  it('lists a user once whatever the pages repeat', () => {
    const out = usersWithListings([user('dev-1'), user('dev-1')], [{ item_kind: 'ext', developer: 'dev-1' }]);
    assert.equal(out.length, 1);
    assert.equal(out[0].extensions_count, 1);
  });
});

describe('reviewerAction', () => {
  const controller = { is_controller: true };
  const admin = { is_controller: false };

  it('lets an admin remove a reviewer but not appoint one', () => {
    assert.equal(reviewerAction(user('r', { is_reviewer: true }), admin), 'remove');
    assert.equal(reviewerAction(user('dev-1'), admin), null);
  });

  it('lets a controller appoint and remove', () => {
    assert.equal(reviewerAction(user('dev-1'), controller), 'appoint');
    assert.equal(reviewerAction(user('r', { is_reviewer: true }), controller), 'remove');
  });

  it('offers nothing on an admin row', () => {
    assert.equal(reviewerAction(user('a', { is_admin: true }), controller), null);
  });
});
