// Types of portal-origins.js, which stays JavaScript so that the postbuild script (scripts/write-portal-origins.js)
// can import it with plain Node.
export const DEFAULT_PORTAL_ORIGINS: string[];
export function portalOriginList(configured: string | undefined): string[];
export function isPortalOrigin(origin: string, list: string[]): boolean;
export function isRealmPortal(origin: string): boolean;
export function deployedPortal(): string;
export function isLocalHost(hostname: string): boolean;
