// Where a demo realm sends its visitors for the legal texts. A realm has no portal address of its own, and the demo's
// privacy page and terms (with their "Demo environment" section) live on the demo portal, so every demo realm links
// there, whichever host it was reached from.
export const DEMO_LEGAL_LINKS = [
	{ key: 'environment_bar.privacy', href: 'https://demo.gos.earth/privacy' },
	{ key: 'environment_bar.terms', href: 'https://demo.gos.earth/terms' },
	{ key: 'environment_bar.report', href: 'mailto:contact@realmsgos.org' }
] as const;
