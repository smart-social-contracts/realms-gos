/** Public contact for every *.realmsgos.org host. */
export const CONTACT_EMAIL = "contact@realmsgos.org";
export const CONTACT_MAILTO = `mailto:${CONTACT_EMAIL}`;
export const licenseRequestMailto = (principal: string): string =>
  `${CONTACT_MAILTO}?subject=${encodeURIComponent("Developer license request")}&body=${encodeURIComponent(`Principal: ${principal}`)}`;
