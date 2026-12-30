// Typed wrapper around the marketplace_backend actor.
//
// The auto-generated declarations cover the candid layer; this module
// adds two affordances:
//
//   * Result/Variant unwrapping: every {Ok, Err} variant gets unwrapped
//     into a discriminated union or a thrown error, depending on the
//     caller's preference.
//   * BigInt → number coercion for fields the UI treats as plain
//     numbers (likes, installs, timestamps).

import { marketplace } from './canisters';
import { builtinExtensions, builtinCodices } from './builtin-catalog';
import { listingsOrBuiltinFallback, paginateList } from './verified-filter';
import { collectAll, usersWithListings, type UserRow } from './admin-pages';
import { fileUrl, listFiles } from './file-registry-client';
import { fileContent, packageDigest, packageNamespace, taken, type FileContent, type PackageFile } from './package-digest';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function toNumber(v: any): number {
  if (typeof v === 'bigint') return Number(v);
  if (typeof v === 'number') return v;
  if (v == null) return 0;
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
}

function unwrap<T>(variant: any): T {
  if (!variant) throw new Error('empty result');
  if ('Ok' in variant) return variant.Ok as T;
  if ('Err' in variant) throw new Error(String(variant.Err));
  return variant as T;
}

// ---------------------------------------------------------------------------
// Types (mirroring the candid records)
// ---------------------------------------------------------------------------

export interface ExtensionListing {
  extension_id: string;
  developer: string;
  developer_name: string;
  name: string;
  description: string;
  version: string;
  price_e8s: number;
  icon: string;
  categories: string;
  screenshots: string;
  file_registry_canister_id: string;
  file_registry_namespace: string;
  download_url: string;
  installs: number;
  likes: number;
  verification_status: string;
  verification_notes: string;
  is_active: boolean;
  created_at: number;
  updated_at: number;
}

export interface CodexListing {
  codex_id: string;
  codex_alias: string;
  realm_type: string;
  developer: string;
  developer_name: string;
  name: string;
  description: string;
  version: string;
  price_e8s: number;
  icon: string;
  categories: string;
  file_registry_canister_id: string;
  file_registry_namespace: string;
  installs: number;
  likes: number;
  verification_status: string;
  verification_notes: string;
  is_active: boolean;
  created_at: number;
  updated_at: number;
}

export interface ExtensionInput {
  extension_id: string;
  name: string;
  description: string;
  version: string;
  price_e8s: bigint;
  icon: string;
  categories: string;
  screenshots: string;
  file_registry_canister_id: string;
  file_registry_namespace: string;
  download_url: string;
}

export interface CodexInput {
  codex_id: string;
  realm_type: string;
  name: string;
  description: string;
  version: string;
  price_e8s: bigint;
  icon: string;
  categories: string;
  file_registry_canister_id: string;
  file_registry_namespace: string;
}

export interface AssistantListing {
  assistant_id: string;
  assistant_alias: string;
  developer: string;
  developer_name: string;
  name: string;
  description: string;
  version: string;
  price_e8s: number;
  pricing_summary: string;
  icon: string;
  categories: string;
  runtime: string;
  endpoint_url: string;
  base_model: string;
  requested_role: string;
  requested_permissions: string;
  domains: string;
  languages: string;
  training_data_summary: string;
  eval_report_url: string;
  file_registry_canister_id: string;
  file_registry_namespace: string;
  installs: number;
  likes: number;
  verification_status: string;
  verification_notes: string;
  is_active: boolean;
  created_at: number;
  updated_at: number;
}

export interface AssistantInput {
  assistant_id: string;
  name: string;
  description: string;
  version: string;
  price_e8s: bigint;
  pricing_summary: string;
  icon: string;
  categories: string;
  runtime: string;
  endpoint_url: string;
  base_model: string;
  requested_role: string;
  requested_permissions: string;
  domains: string;
  languages: string;
  training_data_summary: string;
  eval_report_url: string;
  file_registry_canister_id: string;
  file_registry_namespace: string;
}

export interface PurchaseRecord {
  purchase_id: string;
  realm_principal: string;
  item_kind: string;
  item_id: string;
  developer: string;
  price_paid_e8s: number;
  purchased_at: number;
}

export interface LikeRecord {
  item_kind: string;
  item_id: string;
  created_at: number;
}

export interface DeveloperLicense {
  principal: string;
  created_at: number;
  expires_at: number;
  last_payment_id: string;
  last_payment_amount_usd_cents: number;
  payment_method: string;
  note: string;
  is_active: boolean;
}

export interface PendingAudit {
  item_kind: string;
  item_id: string;
  name: string;
  developer: string;
  version: string;
  updated_at: number;
}

export type ItemKind = 'ext' | 'codex' | 'assistant';

export interface UploadTarget {
  namespace: string;
  file_registry_canister_id: string;
}

export interface MyRoles {
  is_controller: boolean;
  is_admin: boolean;
  is_reviewer: boolean;
}

export interface AdminListing {
  item_kind: ItemKind;
  item_id: string;
  name: string;
  developer: string;
  developer_name: string;
  version: string;
  verification_status: string;
  verification_notes: string;
  is_active: boolean;
  installs: number;
  likes: number;
  file_registry_namespace: string;
  created_at: number;
  updated_at: number;
}

export interface AdminUser {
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
  extensions_count: number;
  codices_count: number;
  assistants_count: number;
}

export interface MarketplaceStatus {
  version: string;
  commit: string;
  commit_datetime: string;
  status: string;
  extensions_count: number;
  codices_count: number;
  assistants_count: number;
  purchases_count: number;
  likes_count: number;
  licenses_count: number;
  file_registry_canister_id: string;
  billing_service_principal: string;
  license_price_usd_cents: number;
  license_duration_seconds: number;
  is_caller_controller: boolean;
  dependencies: string[];
  python_version: string;
}

// ---------------------------------------------------------------------------
// Normalisers
// ---------------------------------------------------------------------------

function normExt(raw: any): ExtensionListing {
  return {
    extension_id: String(raw.extension_id ?? ''),
    developer: String(raw.developer ?? ''),
    developer_name: String(raw.developer_name ?? ''),
    name: String(raw.name ?? ''),
    description: String(raw.description ?? ''),
    version: String(raw.version ?? ''),
    price_e8s: toNumber(raw.price_e8s),
    icon: String(raw.icon ?? ''),
    categories: String(raw.categories ?? ''),
    screenshots: String(raw.screenshots ?? ''),
    file_registry_canister_id: String(raw.file_registry_canister_id ?? ''),
    file_registry_namespace: String(raw.file_registry_namespace ?? ''),
    download_url: String(raw.download_url ?? ''),
    installs: toNumber(raw.installs),
    likes: toNumber(raw.likes),
    verification_status: String(raw.verification_status ?? 'unverified'),
    verification_notes: String(raw.verification_notes ?? ''),
    is_active: Boolean(raw.is_active),
    created_at: toNumber(raw.created_at),
    updated_at: toNumber(raw.updated_at),
  };
}

function normAssistant(raw: any): AssistantListing {
  return {
    assistant_id: String(raw.assistant_id ?? ''),
    assistant_alias: String(raw.assistant_alias ?? ''),
    developer: String(raw.developer ?? ''),
    developer_name: String(raw.developer_name ?? ''),
    name: String(raw.name ?? ''),
    description: String(raw.description ?? ''),
    version: String(raw.version ?? ''),
    price_e8s: toNumber(raw.price_e8s),
    pricing_summary: String(raw.pricing_summary ?? ''),
    icon: String(raw.icon ?? ''),
    categories: String(raw.categories ?? ''),
    runtime: String(raw.runtime ?? ''),
    endpoint_url: String(raw.endpoint_url ?? ''),
    base_model: String(raw.base_model ?? ''),
    requested_role: String(raw.requested_role ?? ''),
    requested_permissions: String(raw.requested_permissions ?? ''),
    domains: String(raw.domains ?? ''),
    languages: String(raw.languages ?? ''),
    training_data_summary: String(raw.training_data_summary ?? ''),
    eval_report_url: String(raw.eval_report_url ?? ''),
    file_registry_canister_id: String(raw.file_registry_canister_id ?? ''),
    file_registry_namespace: String(raw.file_registry_namespace ?? ''),
    installs: toNumber(raw.installs),
    likes: toNumber(raw.likes),
    verification_status: String(raw.verification_status ?? 'unverified'),
    verification_notes: String(raw.verification_notes ?? ''),
    is_active: Boolean(raw.is_active),
    created_at: toNumber(raw.created_at),
    updated_at: toNumber(raw.updated_at),
  };
}


function normCodex(raw: any): CodexListing {
  return {
    codex_id: String(raw.codex_id ?? ''),
    codex_alias: String(raw.codex_alias ?? ''),
    realm_type: String(raw.realm_type ?? ''),
    developer: String(raw.developer ?? ''),
    developer_name: String(raw.developer_name ?? ''),
    name: String(raw.name ?? ''),
    description: String(raw.description ?? ''),
    version: String(raw.version ?? ''),
    price_e8s: toNumber(raw.price_e8s),
    icon: String(raw.icon ?? ''),
    categories: String(raw.categories ?? ''),
    file_registry_canister_id: String(raw.file_registry_canister_id ?? ''),
    file_registry_namespace: String(raw.file_registry_namespace ?? ''),
    installs: toNumber(raw.installs),
    likes: toNumber(raw.likes),
    verification_status: String(raw.verification_status ?? 'unverified'),
    verification_notes: String(raw.verification_notes ?? ''),
    is_active: Boolean(raw.is_active),
    created_at: toNumber(raw.created_at),
    updated_at: toNumber(raw.updated_at),
  };
}

function normPurchase(raw: any): PurchaseRecord {
  return {
    purchase_id: String(raw.purchase_id ?? ''),
    realm_principal: String(raw.realm_principal ?? ''),
    item_kind: String(raw.item_kind ?? ''),
    item_id: String(raw.item_id ?? ''),
    developer: String(raw.developer ?? ''),
    price_paid_e8s: toNumber(raw.price_paid_e8s),
    purchased_at: toNumber(raw.purchased_at),
  };
}

function normLike(raw: any): LikeRecord {
  return {
    item_kind: String(raw.item_kind ?? ''),
    item_id: String(raw.item_id ?? ''),
    created_at: toNumber(raw.created_at),
  };
}

function normLicense(raw: any): DeveloperLicense {
  return {
    principal: String(raw.principal ?? ''),
    created_at: toNumber(raw.created_at),
    expires_at: toNumber(raw.expires_at),
    last_payment_id: String(raw.last_payment_id ?? ''),
    last_payment_amount_usd_cents: toNumber(raw.last_payment_amount_usd_cents),
    payment_method: String(raw.payment_method ?? ''),
    note: String(raw.note ?? ''),
    is_active: Boolean(raw.is_active),
  };
}

function normPendingAudit(raw: any): PendingAudit {
  return {
    item_kind: String(raw.item_kind ?? ''),
    item_id: String(raw.item_id ?? ''),
    name: String(raw.name ?? ''),
    developer: String(raw.developer ?? ''),
    version: String(raw.version ?? ''),
    updated_at: toNumber(raw.updated_at),
  };
}

function normAdminListing(raw: any): AdminListing {
  return {
    item_kind: String(raw.item_kind ?? 'ext') as ItemKind,
    item_id: String(raw.item_id ?? ''),
    name: String(raw.name ?? ''),
    developer: String(raw.developer ?? ''),
    developer_name: String(raw.developer_name ?? ''),
    version: String(raw.version ?? ''),
    verification_status: String(raw.verification_status ?? 'unverified'),
    verification_notes: String(raw.verification_notes ?? ''),
    is_active: Boolean(raw.is_active),
    installs: toNumber(raw.installs),
    likes: toNumber(raw.likes),
    file_registry_namespace: String(raw.file_registry_namespace ?? ''),
    created_at: toNumber(raw.created_at),
    updated_at: toNumber(raw.updated_at),
  };
}

function normUserRow(raw: any): UserRow {
  return {
    principal: String(raw.principal ?? ''),
    display_name: String(raw.display_name ?? ''),
    is_admin: Boolean(raw.is_admin),
    is_reviewer: Boolean(raw.is_reviewer),
    is_suspended: Boolean(raw.is_suspended),
    suspended_reason: String(raw.suspended_reason ?? ''),
    has_license: Boolean(raw.has_license),
    license_active: Boolean(raw.license_active),
    license_expires_at: toNumber(raw.license_expires_at),
    license_payment_method: String(raw.license_payment_method ?? ''),
    license_note: String(raw.license_note ?? ''),
  };
}

function normAdminUser(raw: any): AdminUser {
  return {
    principal: String(raw.principal ?? ''),
    display_name: String(raw.display_name ?? ''),
    is_admin: Boolean(raw.is_admin),
    is_reviewer: Boolean(raw.is_reviewer),
    is_suspended: Boolean(raw.is_suspended),
    suspended_reason: String(raw.suspended_reason ?? ''),
    has_license: Boolean(raw.has_license),
    license_active: Boolean(raw.license_active),
    license_expires_at: toNumber(raw.license_expires_at),
    license_payment_method: String(raw.license_payment_method ?? ''),
    license_note: String(raw.license_note ?? ''),
    extensions_count: toNumber(raw.extensions_count),
    codices_count: toNumber(raw.codices_count),
    assistants_count: toNumber(raw.assistants_count),
  };
}

function unwrapJson(raw: string): any {
  const r = JSON.parse(raw);
  if (r && r.success === false) throw new Error(String(r.error ?? 'failed'));
  return r;
}

function fallbackExtensions(canisterItems: ExtensionListing[], verifiedOnly: boolean): ExtensionListing[] {
  return listingsOrBuiltinFallback(canisterItems, builtinExtensions, verifiedOnly);
}

function fallbackCodices(canisterItems: CodexListing[], verifiedOnly: boolean): CodexListing[] {
  return listingsOrBuiltinFallback(canisterItems, builtinCodices, verifiedOnly);
}

/** A listing its owner offered to another principal, until it is accepted or expires_at (nanoseconds). */
export interface TransferOffer {
  item_kind: ItemKind;
  item_id: string;
  offered_by: string;
  offered_to: string;
  expires_at: number;
  /** The listing of the other kind that changes hands with it ("codex:<id>"), or "". */
  along: string;
}

/** What a reviewer approves: a version's package as the marketplace's registry holds it, hashed in the browser. */
export interface PackageForReview {
  registry: string;
  namespace: string;
  version: string;
  digest: string;
  /** Each file the digest covers, with its content decoded from the bytes that were hashed (one fetch). */
  files: (PackageFile & { content: FileContent })[];
}

/** One page of a paged list or search, newest first. */
export interface ListingPage<T> {
  listings: T[];
  /** Pass back for the next page; 0n once nothing more remains. */
  next_cursor: bigint;
}

type RawPage = { listings: any[]; next_cursor: bigint };

// The canister reads a bounded number of rows per call, so one call can come
// back short while more remain: call again until `count` listings or the end.
async function fillPage<T>(
  fetch: (cursor: bigint, count: bigint) => Promise<RawPage>,
  norm: (raw: any) => T,
  cursor: bigint,
  count: number,
): Promise<ListingPage<T>> {
  const listings: T[] = [];
  let next = cursor;
  for (let call = 0; call < 10; call++) {
    const r = await fetch(next, BigInt(count - listings.length));
    listings.push(...r.listings.map(norm));
    next = r.next_cursor;
    if (next === 0n || listings.length >= count) break;
  }
  return { listings, next_cursor: next };
}

function matchesQuery(text: string, q: string): boolean {
  const lower = q.toLowerCase();
  return text.toLowerCase().includes(lower);
}

function normStatus(raw: any): MarketplaceStatus {
  return {
    version: String(raw.version ?? ''),
    commit: String(raw.commit ?? ''),
    commit_datetime: String(raw.commit_datetime ?? ''),
    status: String(raw.status ?? ''),
    extensions_count: toNumber(raw.extensions_count),
    codices_count: toNumber(raw.codices_count),
    assistants_count: toNumber(raw.assistants_count),
    purchases_count: toNumber(raw.purchases_count),
    likes_count: toNumber(raw.likes_count),
    licenses_count: toNumber(raw.licenses_count),
    file_registry_canister_id: String(raw.file_registry_canister_id ?? ''),
    billing_service_principal: String(raw.billing_service_principal ?? ''),
    license_price_usd_cents: toNumber(raw.license_price_usd_cents),
    license_duration_seconds: toNumber(raw.license_duration_seconds),
    is_caller_controller: Boolean(raw.is_caller_controller),
    dependencies: Array.isArray(raw.dependencies) ? raw.dependencies.map(String) : [],
    python_version: String(raw.python_version ?? ''),
  };
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

export const marketplaceClient = {
  // --- status / config -------------------------------------------------
  async getStatus(): Promise<MarketplaceStatus> {
    const r = await marketplace.status();
    return normStatus(unwrap<any>(r));
  },
  async getFileRegistryCanisterId(): Promise<string> {
    return String(await marketplace.get_file_registry_canister_id_q());
  },
  async getLicensePricing() {
    const r = await marketplace.get_license_pricing_q();
    return {
      license_price_usd_cents: toNumber(r.license_price_usd_cents),
      license_duration_seconds: toNumber(r.license_duration_seconds),
    };
  },

  // --- extensions ------------------------------------------------------
  async createExtension(input: ExtensionInput): Promise<string> {
    const r = await marketplace.create_extension(input);
    return unwrap<string>(r);
  },
  async updateExtension(input: ExtensionInput): Promise<string> {
    const r = await marketplace.update_extension(input);
    return unwrap<string>(r);
  },
  async delistExtension(extensionId: string): Promise<string> {
    const r = await marketplace.delist_extension(extensionId);
    return unwrap<string>(r);
  },
  async getExtensionDetails(id: string): Promise<ExtensionListing> {
    try {
      const r = await marketplace.get_extension_details(id);
      return normExt(unwrap<any>(r));
    } catch {
      const found = builtinExtensions.find((e) => e.extension_id === id);
      if (found) return found;
      throw new Error(`Extension '${id}' not found`);
    }
  },
  async listExtensions(page: number, perPage: number, verifiedOnly = true): Promise<{
    listings: ExtensionListing[];
    total_count: number;
    page: number;
    per_page: number;
  }> {
    try {
      const r = await marketplace.list_marketplace_extensions(BigInt(page), BigInt(perPage), verifiedOnly);
      const listings = r.listings.map(normExt);
      if (listings.length > 0) {
        return { listings, total_count: toNumber(r.total_count), page: toNumber(r.page), per_page: toNumber(r.per_page) };
      }
    } catch { /* fall through — empty or offline, never fake Verified */ }
    return paginateList(fallbackExtensions([], verifiedOnly), page, perPage);
  },
  async searchExtensions(q: string, verifiedOnly = true): Promise<ExtensionListing[]> {
    try {
      const r = await marketplace.search_extensions(q, verifiedOnly);
      const items = (r as any[]).map(normExt);
      if (items.length > 0) return items;
    } catch { /* fall through */ }
    const matches = builtinExtensions.filter(
      (e) => matchesQuery(e.name, q) || matchesQuery(e.description, q) || matchesQuery(e.categories, q),
    );
    return listingsOrBuiltinFallback([], matches, verifiedOnly);
  },
  async listExtensionsPage(cursor: bigint, count: number, verifiedOnly = true): Promise<ListingPage<ExtensionListing>> {
    try {
      const page = await fillPage(
        (c, n) => marketplace.list_marketplace_extensions_page(c, n, verifiedOnly), normExt, cursor, count,
      );
      if (cursor !== 0n || page.listings.length > 0 || page.next_cursor !== 0n) return page;
    } catch (e) {
      if (cursor !== 0n) throw e;
    }
    // First page empty or offline: the built-in catalog, never fake Verified
    return { listings: fallbackExtensions([], verifiedOnly), next_cursor: 0n };
  },
  async searchExtensionsPage(q: string, cursor: bigint, count: number, verifiedOnly = true): Promise<ListingPage<ExtensionListing>> {
    try {
      const page = await fillPage(
        (c, n) => marketplace.search_extensions_page(q, c, n, verifiedOnly), normExt, cursor, count,
      );
      if (cursor !== 0n || page.listings.length > 0 || page.next_cursor !== 0n) return page;
    } catch (e) {
      if (cursor !== 0n) throw e;
    }
    const matches = builtinExtensions.filter(
      (e) => matchesQuery(e.name, q) || matchesQuery(e.description, q) || matchesQuery(e.categories, q),
    );
    return { listings: listingsOrBuiltinFallback([], matches, verifiedOnly), next_cursor: 0n };
  },
  async getMyExtensions(): Promise<ExtensionListing[]> {
    const r = await marketplace.get_my_extensions();
    return (r as any[]).map(normExt);
  },

  // --- codices ---------------------------------------------------------
  async createCodex(input: CodexInput): Promise<string> {
    const r = await marketplace.create_codex(input);
    return unwrap<string>(r);
  },
  async delistCodex(codexId: string): Promise<string> {
    const r = await marketplace.delist_codex(codexId);
    return unwrap<string>(r);
  },
  async getCodexDetails(id: string): Promise<CodexListing> {
    try {
      const r = await marketplace.get_codex_details(id);
      return normCodex(unwrap<any>(r));
    } catch {
      const found = builtinCodices.find((c) => c.codex_id === id);
      if (found) return found;
      throw new Error(`Codex '${id}' not found`);
    }
  },
  async listCodices(page: number, perPage: number, verifiedOnly = true): Promise<{
    listings: CodexListing[];
    total_count: number;
    page: number;
    per_page: number;
  }> {
    try {
      const r = await marketplace.list_marketplace_codices(BigInt(page), BigInt(perPage), verifiedOnly);
      const listings = r.listings.map(normCodex);
      if (listings.length > 0) {
        return { listings, total_count: toNumber(r.total_count), page: toNumber(r.page), per_page: toNumber(r.per_page) };
      }
    } catch { /* fall through — empty or offline, never fake Verified */ }
    return paginateList(fallbackCodices([], verifiedOnly), page, perPage);
  },
  async searchCodices(q: string, verifiedOnly = true): Promise<CodexListing[]> {
    try {
      const r = await marketplace.search_codices(q, verifiedOnly);
      const items = (r as any[]).map(normCodex);
      if (items.length > 0) return items;
    } catch { /* fall through */ }
    const matches = builtinCodices.filter(
      (c) => matchesQuery(c.name, q) || matchesQuery(c.description, q) || matchesQuery(c.categories, q),
    );
    return listingsOrBuiltinFallback([], matches, verifiedOnly);
  },
  async listCodicesPage(cursor: bigint, count: number, verifiedOnly = true): Promise<ListingPage<CodexListing>> {
    try {
      const page = await fillPage(
        (c, n) => marketplace.list_marketplace_codices_page(c, n, verifiedOnly), normCodex, cursor, count,
      );
      if (cursor !== 0n || page.listings.length > 0 || page.next_cursor !== 0n) return page;
    } catch (e) {
      if (cursor !== 0n) throw e;
    }
    return { listings: fallbackCodices([], verifiedOnly), next_cursor: 0n };
  },
  async searchCodicesPage(q: string, cursor: bigint, count: number, verifiedOnly = true): Promise<ListingPage<CodexListing>> {
    try {
      const page = await fillPage(
        (c, n) => marketplace.search_codices_page(q, c, n, verifiedOnly), normCodex, cursor, count,
      );
      if (cursor !== 0n || page.listings.length > 0 || page.next_cursor !== 0n) return page;
    } catch (e) {
      if (cursor !== 0n) throw e;
    }
    const matches = builtinCodices.filter(
      (c) => matchesQuery(c.name, q) || matchesQuery(c.description, q) || matchesQuery(c.categories, q),
    );
    return { listings: listingsOrBuiltinFallback([], matches, verifiedOnly), next_cursor: 0n };
  },
  async getMyCodices(): Promise<CodexListing[]> {
    const r = await marketplace.get_my_codices();
    return (r as any[]).map(normCodex);
  },

  // --- assistants -----------------------------------------------------
  async createAssistant(input: AssistantInput): Promise<string> {
    const r = await marketplace.create_assistant(input);
    return unwrap<string>(r);
  },
  async updateAssistant(input: AssistantInput): Promise<string> {
    const r = await marketplace.update_assistant(input);
    return unwrap<string>(r);
  },
  async delistAssistant(assistantId: string): Promise<string> {
    const r = await marketplace.delist_assistant(assistantId);
    return unwrap<string>(r);
  },
  async getAssistantDetails(id: string): Promise<AssistantListing> {
    const r = await marketplace.get_assistant_details(id);
    return normAssistant(unwrap<any>(r));
  },
  async listAssistants(page: number, perPage: number, verifiedOnly = true): Promise<{
    listings: AssistantListing[];
    total_count: number;
    page: number;
    per_page: number;
  }> {
    const r = await marketplace.list_marketplace_assistants(BigInt(page), BigInt(perPage), verifiedOnly);
    return {
      listings: r.listings.map(normAssistant),
      total_count: toNumber(r.total_count),
      page: toNumber(r.page),
      per_page: toNumber(r.per_page),
    };
  },
  async searchAssistants(q: string, verifiedOnly = true): Promise<AssistantListing[]> {
    const r = await marketplace.search_assistants(q, verifiedOnly);
    return (r as any[]).map(normAssistant);
  },
  async listAssistantsPage(cursor: bigint, count: number, verifiedOnly = true): Promise<ListingPage<AssistantListing>> {
    return fillPage(
      (c, n) => marketplace.list_marketplace_assistants_page(c, n, verifiedOnly), normAssistant, cursor, count,
    );
  },
  async searchAssistantsPage(q: string, cursor: bigint, count: number, verifiedOnly = true): Promise<ListingPage<AssistantListing>> {
    return fillPage(
      (c, n) => marketplace.search_assistants_page(q, c, n, verifiedOnly), normAssistant, cursor, count,
    );
  },
  async getMyAssistants(): Promise<AssistantListing[]> {
    const r = await marketplace.get_my_assistants();
    return (r as any[]).map(normAssistant);
  },
  async buyAssistant(id: string): Promise<string> {
    return unwrap<string>(await marketplace.buy_assistant(id));
  },
  async hasPurchasedAssistant(realm: string, id: string): Promise<boolean> {
    return Boolean(await marketplace.has_purchased_assistant(realm, id));
  },

  // --- purchases / likes ----------------------------------------------
  async buyExtension(id: string): Promise<string> {
    return unwrap<string>(await marketplace.buy_extension(id));
  },
  async buyCodex(id: string): Promise<string> {
    return unwrap<string>(await marketplace.buy_codex(id));
  },
  async hasPurchasedExtension(realm: string, id: string): Promise<boolean> {
    return Boolean(await marketplace.has_purchased_extension(realm, id));
  },
  async hasPurchasedCodex(realm: string, id: string): Promise<boolean> {
    return Boolean(await marketplace.has_purchased_codex(realm, id));
  },
  async getMyPurchases(): Promise<PurchaseRecord[]> {
    const r = await marketplace.get_my_purchases();
    return (r as any[]).map(normPurchase);
  },
  async likeItem(kind: 'ext' | 'codex' | 'assistant', id: string): Promise<string> {
    return unwrap<string>(await marketplace.like_item(kind, id));
  },
  async unlikeItem(kind: 'ext' | 'codex' | 'assistant', id: string): Promise<string> {
    return unwrap<string>(await marketplace.unlike_item(kind, id));
  },
  async hasLiked(principal: string, kind: 'ext' | 'codex' | 'assistant', id: string): Promise<boolean> {
    return Boolean(await marketplace.has_liked(principal, kind, id));
  },
  async myLikes(): Promise<LikeRecord[]> {
    const r = await marketplace.my_likes();
    return (r as any[]).map(normLike);
  },

  // --- rankings --------------------------------------------------------
  async topExtensionsByDownloads(n = 20, verifiedOnly = true): Promise<ExtensionListing[]> {
    try {
      const r = await marketplace.top_extensions_by_downloads(BigInt(n), verifiedOnly);
      const items = (r as any[]).map(normExt);
      if (items.length > 0) return items;
    } catch { /* fall through */ }
    return fallbackExtensions([], verifiedOnly).slice(0, n);
  },
  async topExtensionsByLikes(n = 20, verifiedOnly = true): Promise<ExtensionListing[]> {
    try {
      const r = await marketplace.top_extensions_by_likes(BigInt(n), verifiedOnly);
      const items = (r as any[]).map(normExt);
      if (items.length > 0) return items;
    } catch { /* fall through */ }
    return fallbackExtensions([], verifiedOnly).slice(0, n);
  },
  async topCodicesByDownloads(n = 20, verifiedOnly = true): Promise<CodexListing[]> {
    try {
      const r = await marketplace.top_codices_by_downloads(BigInt(n), verifiedOnly);
      const items = (r as any[]).map(normCodex);
      if (items.length > 0) return items;
    } catch { /* fall through */ }
    return fallbackCodices([], verifiedOnly).slice(0, n);
  },
  async topCodicesByLikes(n = 20, verifiedOnly = true): Promise<CodexListing[]> {
    try {
      const r = await marketplace.top_codices_by_likes(BigInt(n), verifiedOnly);
      const items = (r as any[]).map(normCodex);
      if (items.length > 0) return items;
    } catch { /* fall through */ }
    return fallbackCodices([], verifiedOnly).slice(0, n);
  },
  async topAssistantsByDownloads(n = 20, verifiedOnly = true): Promise<AssistantListing[]> {
    const r = await marketplace.top_assistants_by_downloads(BigInt(n), verifiedOnly);
    return (r as any[]).map(normAssistant);
  },
  async topAssistantsByLikes(n = 20, verifiedOnly = true): Promise<AssistantListing[]> {
    const r = await marketplace.top_assistants_by_likes(BigInt(n), verifiedOnly);
    return (r as any[]).map(normAssistant);
  },

  // --- licenses --------------------------------------------------------
  async checkLicense(principal: string): Promise<DeveloperLicense> {
    const r = await marketplace.check_license(principal);
    return normLicense(unwrap<any>(r));
  },
  async getLicenseStatus(): Promise<DeveloperLicense | null> {
    try {
      const r = await marketplace.get_license_status();
      return normLicense(unwrap<any>(r));
    } catch {
      return null;
    }
  },
  async grantManualLicense(principal: string, durationSeconds: number, note: string): Promise<string> {
    return unwrap<string>(await marketplace.grant_manual_license(principal, BigInt(durationSeconds), note));
  },
  async revokeLicense(principal: string): Promise<string> {
    return unwrap<string>(await marketplace.revoke_license(principal));
  },

  // --- verification ----------------------------------------------------
  async requestAudit(kind: 'ext' | 'codex' | 'assistant', id: string): Promise<string> {
    return unwrap<string>(await marketplace.request_audit(kind, id));
  },
  async setVerificationStatus(kind: 'ext' | 'codex' | 'assistant', id: string, status: string, notes: string): Promise<string> {
    return unwrap<string>(await marketplace.set_verification_status(kind, id, status, notes));
  },
  /** The whole reviewer queue, most recently changed first, read a page at a time. */
  async listPendingAudits(): Promise<PendingAudit[]> {
    const rows = await collectAll(async (cursor) => {
      const r: any = await marketplace.list_pending_audits_page(cursor, 100n);
      return { rows: r.listings as any[], next_cursor: BigInt(r.next_cursor) };
    });
    return rows.map(normPendingAudit).sort((a, b) => b.updated_at - a.updated_at);
  },
  /** Reject the version on offer, stamping the decision onto the file registry. */
  async reviewListing(kind: ItemKind, id: string, approve: boolean, notes: string): Promise<any> {
    return unwrapJson(String(await marketplace.review_listing(kind, id, approve, notes)));
  },
  /** Approve or reject `version` of a listing, naming the package digest the reviewer saw (packageForReview). */
  async reviewPackage(kind: ItemKind, id: string, version: string, digest: string, approve: boolean, notes: string): Promise<any> {
    return unwrapJson(String(await marketplace.review_package(kind, id, version, digest, approve, notes)));
  },
  /**
   * The package a review of `version` vouches for: the files a realm installs from the marketplace's own registry, in
   * the namespace of that version, fetched and hashed here. Never the canister or namespace a listing names.
   */
  async packageForReview(kind: ItemKind, id: string, version: string): Promise<PackageForReview> {
    const registry = await this.getFileRegistryCanisterId();
    if (!registry) throw new Error('the marketplace has no file registry configured');
    const namespace = packageNamespace(kind, id, version);
    const fetchBytes = async (path: string) => {
      const resp = await fetch(fileUrl(registry, namespace, path));
      if (!resp.ok) throw new Error(`${namespace}/${path}: HTTP ${resp.status}`);
      return new Uint8Array(await resp.arrayBuffer());
    };
    const listed = await listFiles(registry, namespace);
    const manifestBytes = await fetchBytes('manifest.json');
    const manifest = JSON.parse(new TextDecoder().decode(manifestBytes));
    const files = new Map<string, Uint8Array>([['manifest.json', manifestBytes]]);
    for (const f of listed) {
      if (f.path !== 'manifest.json' && taken(f.path, manifest)) files.set(f.path, await fetchBytes(f.path));
    }
    const { digest, files: hashed } = await packageDigest(files);
    // What the panel shows of each file comes from the same bytes the digest was computed from: no second fetch.
    return { registry, namespace, version, digest,
             files: hashed.map((f) => ({ ...f, content: fileContent(files.get(f.path)!) })) };
  },

  // --- browser uploads -------------------------------------------------
  /** Whether the caller may upload this item; throws with the reason if not. */
  async checkUpload(kind: ItemKind, id: string, version: string): Promise<UploadTarget> {
    return unwrapJson(String(await marketplace.check_upload(kind, id, version)));
  },
  /** Make the caller a publisher of the item's registry namespace. */
  async prepareUpload(kind: ItemKind, id: string, version: string): Promise<UploadTarget> {
    return unwrapJson(String(await marketplace.prepare_upload(kind, id, version)));
  },

  // --- roles / admin ---------------------------------------------------
  async getMyRoles(): Promise<MyRoles> {
    try {
      const r: any = await marketplace.get_my_roles();
      return {
        is_controller: Boolean(r.is_controller),
        is_admin: Boolean(r.is_admin),
        is_reviewer: Boolean(r.is_reviewer),
      };
    } catch {
      return { is_controller: false, is_admin: false, is_reviewer: false };
    }
  },
  async listAdmins(): Promise<string[]> {
    return ((await marketplace.list_admins()) as any[]).map(String);
  },
  async listReviewers(): Promise<string[]> {
    return ((await marketplace.list_reviewers()) as any[]).map(String);
  },
  async addReviewer(principal: string): Promise<string> {
    return unwrap<string>(await marketplace.add_reviewer(principal));
  },
  async removeReviewer(principal: string): Promise<string> {
    return unwrap<string>(await marketplace.remove_reviewer(principal));
  },
  /** Every listing of every kind, delisted ones included, read a page at a time. */
  async adminListListings(): Promise<AdminListing[]> {
    const rows = await collectAll(async (cursor) => {
      const r: any = await marketplace.admin_list_listings_page(cursor, 100n);
      return { rows: r.listings as any[], next_cursor: BigInt(r.next_cursor) };
    });
    return rows.map(normAdminListing);
  },
  async adminSetListingActive(kind: ItemKind, id: string, active: boolean): Promise<string> {
    return unwrap<string>(await marketplace.admin_set_listing_active(kind, id, active));
  },
  async transferListing(kind: ItemKind, id: string, newDeveloper: string): Promise<string> {
    return unwrap<string>(await marketplace.transfer_listing(kind, id, newDeveloper));
  },
  /** The offers of listings that still hold to the signed-in principal, and those it made. */
  async getMyTransferOffers(): Promise<{ to_me: TransferOffer[]; by_me: TransferOffer[] }> {
    const r: any = await marketplace.get_my_transfer_offers();
    const norm = (o: any): TransferOffer => ({
      item_kind: String(o.item_kind) as ItemKind,
      item_id: String(o.item_id),
      offered_by: String(o.offered_by),
      offered_to: String(o.offered_to),
      expires_at: toNumber(o.expires_at),
      along: String(o.along ?? ''),
    });
    return { to_me: (r.to_me as any[]).map(norm), by_me: (r.by_me as any[]).map(norm) };
  },
  /** Take over a listing offered to the signed-in principal (needs a developer licence). */
  async acceptListingTransfer(kind: ItemKind, id: string): Promise<string> {
    return unwrap<string>(await marketplace.accept_listing_transfer(kind, id));
  },
  /** Withdraw an offer one made, or decline one made to oneself. */
  async cancelListingTransfer(kind: ItemKind, id: string): Promise<string> {
    return unwrap<string>(await marketplace.cancel_listing_transfer(kind, id));
  },
  /**
   * Every user, read a page at a time, and every owner of one of ``listings`` (adminListListings), with what each
   * owns counted from them.
   */
  async adminListUsers(listings: AdminListing[]): Promise<AdminUser[]> {
    const rows = await collectAll(async (cursor) => {
      const r: any = await marketplace.admin_list_users_page(cursor, 100n);
      return { rows: r.users as any[], next_cursor: BigInt(r.next_cursor) };
    });
    return usersWithListings(rows.map(normUserRow), listings).map(normAdminUser);
  },
  /** False while an upgrade's reindex runs: the verified views can then leave listings out. */
  async listingIndexesReady(): Promise<boolean> {
    try {
      return Boolean(await marketplace.listing_indexes_ready());
    } catch {
      return true; // a marketplace without the call has no such reindex
    }
  },
  async adminSetUserSuspended(principal: string, suspended: boolean, reason: string): Promise<string> {
    return unwrap<string>(await marketplace.admin_set_user_suspended(principal, suspended, reason));
  },
  async setDeveloperName(principal: string, name: string): Promise<any> {
    return unwrapJson(String(await marketplace.admin_set_developer_name(JSON.stringify({ principal, name }))));
  },
};

export type {
  ExtensionListing as ExtensionListingType,
  CodexListing as CodexListingType,
  AssistantListing as AssistantListingType,
};
