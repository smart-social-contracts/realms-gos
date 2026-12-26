// The admin and reviewer lists come from the canister a page at a time. These
// helpers walk a list to its end and build the admin page's user table from
// the users and the listings. No canister import, so the unit tests run them.

/** One page of a list: its rows, and the cursor to pass back; 0n once nothing more remains. */
export interface RawListPage<T> {
  rows: T[];
  next_cursor: bigint;
}

// A list longer than this many pages is not walked to its end: the page says so
export const MAX_PAGE_CALLS = 1000;

/** Every row of a paged list: pass next_cursor back until it is 0n. A page can be short while more remain. */
export async function collectAll<T>(
  fetch: (cursor: bigint) => Promise<RawListPage<T>>,
  maxCalls: number = MAX_PAGE_CALLS,
): Promise<T[]> {
  const rows: T[] = [];
  let cursor = 0n;
  for (let call = 0; call < maxCalls; call++) {
    const page = await fetch(cursor);
    rows.push(...page.rows);
    cursor = page.next_cursor;
    if (cursor === 0n) return rows;
  }
  throw new Error(`the list did not end after ${maxCalls} pages`);
}

/** A user as the users pages give them: everything but what they own. */
export interface UserRow {
  principal: string;
  display_name: string;
  is_admin: boolean;
  is_reviewer: boolean;
  is_suspended: boolean;
  suspended_reason: string;
  has_license: boolean;
  license_active: boolean;
  license_expires_at: number;
  license_payment_method: string;
  license_note: string;
}

export interface UserWithCounts extends UserRow {
  extensions_count: number;
  codices_count: number;
  assistants_count: number;
}

const COUNTED: Record<string, 'extensions_count' | 'codices_count' | 'assistants_count'> = {
  ext: 'extensions_count',
  codex: 'codices_count',
  assistant: 'assistants_count',
};

function nobody(principal: string): UserRow {
  return {
    principal,
    display_name: '',
    is_admin: false,
    is_reviewer: false,
    is_suspended: false,
    suspended_reason: '',
    has_license: false,
    license_active: false,
    license_expires_at: 0,
    license_payment_method: '',
    license_note: '',
  };
}

/**
 * The admin page's users: everyone the users pages list, and every owner of a listing they do not (an owner with no
 * licence, name or role), each with what they own counted from the listings. Admins first, then named users by name.
 */
export function usersWithListings(
  users: UserRow[],
  listings: { item_kind: string; developer: string }[],
): UserWithCounts[] {
  const byPrincipal = new Map<string, UserWithCounts>();
  const add = (user: UserRow) => {
    if (user.principal && !byPrincipal.has(user.principal)) {
      byPrincipal.set(user.principal, { ...user, extensions_count: 0, codices_count: 0, assistants_count: 0 });
    }
  };
  users.forEach(add);
  for (const listing of listings) {
    if (!listing.developer) continue;
    add(nobody(listing.developer));
    const field = COUNTED[listing.item_kind];
    if (field) byPrincipal.get(listing.developer)![field] += 1;
  }
  return [...byPrincipal.values()].sort((a, b) => {
    const key = (u: UserWithCounts) => [u.is_admin ? 0 : 1, u.display_name === '' ? 1 : 0];
    const [a1, a2] = key(a);
    const [b1, b2] = key(b);
    if (a1 !== b1) return a1 - b1;
    if (a2 !== b2) return a2 - b2;
    const byName = a.display_name.toLowerCase().localeCompare(b.display_name.toLowerCase());
    return byName !== 0 ? byName : a.principal < b.principal ? -1 : a.principal > b.principal ? 1 : 0;
  });
}

/**
 * The reviewer button a user's row shows the signed-in principal: an admin may remove a reviewer, only a controller
 * appoints one (the canister checks both again). An admin's row has none, since an admin is no reviewer.
 */
export function reviewerAction(
  row: Pick<UserRow, 'is_admin' | 'is_reviewer'>,
  viewer: { is_controller: boolean },
): 'remove' | 'appoint' | null {
  if (row.is_admin) return null;
  if (row.is_reviewer) return 'remove';
  return viewer.is_controller ? 'appoint' : null;
}
