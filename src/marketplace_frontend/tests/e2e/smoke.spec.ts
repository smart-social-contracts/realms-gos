/**
 * Smoke tests for the marketplace_frontend SPA.
 *
 * These tests don't require a running marketplace_backend canister to
 * pass — they only verify that:
 *   - the page renders with the expected layout (nav, headings, footer);
 *   - the kind/metric toggles on Top Charts respond to clicks;
 *   - the upload page correctly gates on Internet Identity sign-in;
 *   - the my-purchases / developer pages also require sign-in.
 *
 * If a backend is reachable the Top Charts grid will populate; if not,
 * the spec still passes because we never assert presence of items.
 *
 * Set PLAYWRIGHT_BASE_URL to the deployed marketplace_frontend URL
 * before running, e.g.:
 *
 *   PLAYWRIGHT_BASE_URL=http://uzt4z-lp777-77774-qaabq-cai.localhost:4943 \
 *     npx playwright test
 */

import { expect, test, type Locator, type Page } from '@playwright/test';

test.describe('marketplace_frontend smoke', () => {
  test('home door has no env/version chips and keeps the catalog', async ({ page }) => {
    await page.goto('/');

    await expect(page).toHaveTitle('Realms GOS - The Governance Operating System');
    await expect(page.getByRole('heading', { name: 'The Governance Operating System' })).toBeVisible();
    await expect(page.locator('.landing-wordmark img[src="/images/logo_horizontal.svg"]')).toBeVisible();
    await expect(page.locator('.landing-bg canvas')).toBeVisible();
    await expect(page.locator('.brand img[src="/images/logo_sphere_only.svg"]')).toHaveCount(1);
    await expect(page.locator('.scroll-cue')).toBeVisible();
    await expect(page.locator('.scroll-flag, .scroll-pennant')).toHaveCount(0);
    await expect(page.getByRole('heading', { name: 'Realms GOS' })).toHaveCount(0);
    await expect(page.getByText(/Decentralized governance realms/i)).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'What is it?' })).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'What is this?' })).toHaveAttribute('href', '/about');
    await expect(page.getByRole('button', { name: 'Sign in' }).first()).toBeVisible();
    await expect(page.getByText(/Built on the Internet Computer with/i)).toBeVisible();
    await expect(page.getByRole('button', { name: 'Browse marketplace' })).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Launch your realm' })).toHaveCount(0);
    await expect(page.getByText(/test environment/i)).toHaveCount(0);
    await expect(page.getByText(/realms gos main/i)).toHaveCount(0);
    await expect(page.locator('.landing-badges, .badge-env, .badge-version')).toHaveCount(0);

    await expect(page.getByRole('link', { name: /^About$/ })).toHaveCount(0);
    await expect(page.locator('section.trust')).toHaveCount(0);
    await expect(page.getByText(/100%\s*on-chain/i)).toHaveCount(0);
    await expect(page.getByRole('tab', { name: /Extensions/i })).toBeVisible();
  });

  test('about route recycles Realms GOS landing sections', async ({ page }) => {
    await page.goto('/about');

    for (const name of ['What is a Governance Operating System?', 'Our world is a computer. It has been hacked.', 'How the system gets hacked', 'In the era of AI', 'We can make it expensive', 'Cooperation that scales', 'Realms GOS: a GOS you can try today']) {
      await expect(page.getByRole('heading', { name })).toBeVisible();
    }
    await expect(page.locator('.about-hero').getByRole('link', { name: 'Try the demo' })).toHaveAttribute('href', 'https://demo.gos.earth');
    await expect(page.locator('.about-hero')).toContainText("We can't have safe AI without trustworthy institutions");
    await expect(page.getByRole('link', { name: 'See the code on GitHub' })).toBeVisible();
    await expect(page.locator('.about li')).toHaveCount(6 + 7);
    await expect(page.locator('.about tbody tr')).toHaveText([/^A who acts/, /^B the action/, /^C who gets paid/, /^D who watches/, /^E the public/]);
    for (const [i, name] of ['world-hacked', 'action-hacked', 'action-gos', 'world-gos'].entries()) {
      const drawing = page.locator('.about .picture img').nth(i);
      await drawing.scrollIntoViewIfNeeded();
      await expect(drawing).toHaveAttribute('src', `/images/${name}.svg`);
      await expect.poll(() => drawing.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
    }
    for (const name of ['globe', 'codex', 'budget']) {
      const screen = page.locator(`.about img[src="/images/demo-${name}.webp"]`);
      await screen.scrollIntoViewIfNeeded();
      await expect.poll(() => screen.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
    }
    await expect(page.getByText(/passport/i)).toHaveCount(0);
    await expect(page.getByText(/test environment/i)).toHaveCount(0);
    await expect(page.getByText(/realms gos main/i)).toHaveCount(0);
    const videos = page.locator('.about-hero #videos').getByRole('link');
    await expect(videos).toHaveCount(2);
    await expect(videos.first()).toHaveAttribute('href', 'https://youtu.be/BvizDBM0YgM');
    await expect(videos.last()).toHaveAttribute('href', 'https://youtu.be/L984uwSLjOs');
    await expect(page.locator('iframe')).toHaveCount(0);
  });

  test('home catalog below the landing hero still toggles', async ({ page }) => {
    await page.goto('/');

    const catalog = page.locator('#catalog');
    await catalog.scrollIntoViewIfNeeded();
    await expect(page.getByRole('link', { name: /Realms Marketplace/i })).toBeVisible();
    await expect(page.getByRole('link', { name: /^About$/ })).toHaveCount(0);

    await expect(page.getByRole('tab', { name: /Extensions/i })).toBeVisible();
    await expect(page.getByRole('tab', { name: /Codices/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Most Downloaded/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Most Liked/i })).toBeVisible();

    const verifiedOnly = page.locator('.verified-toggle input[type="checkbox"]');
    await expect(verifiedOnly).toBeChecked();

    await page.getByRole('button', { name: /Most Liked/i }).click();
    await page.getByRole('tab', { name: /Codices/i }).click();

    const footerCard = page.locator('.footer-card');
    await expect(footerCard).toBeVisible();
    // Scoped to the footer: the home page has its own "Built on the Internet Computer" credit.
    await expect(footerCard.getByText(/built on the/i)).toBeVisible();
    await expect(footerCard).toHaveCSS('border-top-width', '0px');
    await expect(footerCard).toHaveCSS('border-left-width', '0px');
  });

  test('nav links the forum only when /canister_ids.js names one', async ({ page }) => {
    const nav = page.locator('nav.actions');

    await page.goto('/about');
    await expect(nav.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await expect(nav.getByRole('link', { name: 'Forum' })).toHaveCount(0);

    await page.route('**/canister_ids.js', (route) =>
      route.fulfill({
        contentType: 'application/javascript',
        body: 'globalThis.__CANISTER_IDS = {"gos_environment": "staging", "forum_url": "https://forum.staging.realmsgos.org"};',
      })
    );
    await page.goto('/about');
    await expect(nav.getByRole('link', { name: 'Forum' })).toHaveAttribute('href', 'https://forum.staging.realmsgos.org');

    await page.setViewportSize({ width: 375, height: 740 });
    await page.goto('/');
    const button = page.locator('.hero-chrome').getByRole('link', { name: 'Forum' });
    await expect(button).toHaveAttribute('href', 'https://forum.staging.realmsgos.org');
    await button.click({ trial: true });

    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto('/?locale=fr');
    await expect(button).toBeVisible();
    const about = await page.locator('.hero-chrome-about').boundingBox();
    expect(about!.x + about!.width).toBeLessThanOrEqual((await button.boundingBox())!.x);
  });

  test('extensions page renders search input, sort dropdown, and verified-only filter', async ({ page }) => {
    await page.goto('/extensions');
    await expect(page.getByRole('heading', { name: 'Extensions' })).toBeVisible();
    await expect(page.getByPlaceholder('Search extensions…')).toBeVisible();
    await expect(page.getByText(/Verified only/i)).toBeVisible();
    await expect(page.locator('.verified-toggle input[type="checkbox"]')).toBeChecked();
    // Sort dropdown with the three options the plan calls out.
    const sort = page.locator('select');
    await expect(sort).toBeVisible();
    const optionTexts = await sort.locator('option').allInnerTexts();
    expect(optionTexts).toEqual(expect.arrayContaining(['Newest', 'Most installs', 'Most likes']));
    // Switching sort should not throw.
    await sort.selectOption('installs');
    await sort.selectOption('likes');
  });

  test('codices page renders search input + sort dropdown', async ({ page }) => {
    await page.goto('/codices');
    await expect(page.getByRole('heading', { name: 'Codices' })).toBeVisible();
    await expect(page.getByPlaceholder('Search codices…')).toBeVisible();
    const sort = page.locator('select');
    await expect(sort).toBeVisible();
    const optionTexts = await sort.locator('option').allInnerTexts();
    expect(optionTexts).toEqual(expect.arrayContaining(['Newest', 'Most installs', 'Most likes']));
  });

  test('assistants page renders search input, domain + sort dropdowns', async ({ page }) => {
    await page.goto('/assistants');
    await expect(page.getByRole('heading', { name: 'AI Assistants' })).toBeVisible();
    await expect(page.getByPlaceholder('Search assistants…')).toBeVisible();
    // Domain + sort selects both present.
    const selects = page.locator('select');
    await expect(selects).toHaveCount(2);
  });

  test('home catalog has Assistants kind toggle', async ({ page }) => {
    await page.goto('/');
    await page.locator('#catalog').scrollIntoViewIfNeeded();
    await expect(page.getByRole('tab', { name: /^Assistants$/ })).toBeVisible();
    await page.getByRole('tab', { name: /^Assistants$/ }).click();
  });

  test('upload page gates on sign-in', async ({ page }) => {
    await page.goto('/upload');
    await expect(page.getByRole('heading', { name: 'Upload' })).toBeVisible();
    await expect(page.getByText(/Sign in required/i)).toBeVisible();
    await expect(page.getByText(/Publishing needs an active developer license/i)).toBeVisible();
  });

  test('my-purchases page gates on sign-in', async ({ page }) => {
    await page.goto('/my-purchases');
    await expect(page.getByRole('heading', { name: 'My Purchases' })).toBeVisible();
    await expect(page.getByText(/Sign in to view your purchases/i)).toBeVisible();
  });

  test('developer page gates on sign-in', async ({ page }) => {
    await page.goto('/developer');
    await expect(page.getByRole('heading', { name: 'Developer' })).toBeVisible();
    await expect(page.getByText(/Sign in required/i)).toBeVisible();
  });

  test('the Developer Terms have a page, which holds no text of its own', async ({ page }) => {
    await page.goto('/developer-terms');
    await expect(page.getByRole('heading', { level: 1, name: 'Developer Terms' })).toBeVisible();
    await expect(page.locator('article').getByText(/not been published here yet|could not be loaded/)).toBeVisible();
  });

  test('extension detail renders Overview/Files tabs (when listing exists)', async ({ page }) => {
    // Browse extensions and follow the first card if any exist; otherwise
    // skip — this makes the test backend-aware without hard-coding ids.
    await page.goto('/extensions');
    // Give the SPA a moment to fetch listings before deciding.
    await page.waitForTimeout(2500);
    const firstLink = page.locator('a.card').first();
    if ((await firstLink.count()) === 0) {
      test.skip(true, 'No extensions listed in this environment');
    }
    await firstLink.click();
    await expect(page.getByRole('tab', { name: 'Overview' })).toBeVisible();
    await expect(page.getByRole('tab', { name: /^Files/ })).toBeVisible();
    await page.getByRole('tab', { name: /^Files/ }).click();
    await expect(page.getByRole('tab', { name: /^Files/ })).toHaveAttribute('aria-selected', 'true');
  });
});

test.describe('signing in, on the dev server for its test sign-in', () => {
  test.use({ baseURL: 'http://localhost:4174', contextOptions: { reducedMotion: 'reduce' } });
  test.describe.configure({ timeout: 60_000 });
  const slowly = expect.configure({ timeout: 20_000 });

  const topbar = (page: Page) => page.locator('.topbar');
  const landing = (page: Page) => page.locator('.hero-chrome');
  const path = (page: Page) => new URL(page.url()).pathname;
  const pressUnderTestBanner = (where: Locator, name: string) => where.getByRole('button', { name }).dispatchEvent('click');
  const signOut = (page: Page) => pressUnderTestBanner(topbar(page), 'Sign out');
  const signInAtTheBar = async (page: Page) => {
    await pressUnderTestBanner(topbar(page), 'Sign in');
    await slowly(topbar(page).getByRole('button', { name: 'Sign out' })).toBeVisible();
    await page.waitForTimeout(500);
  };

  test('signing in while browsing stays on the page, and the account button opens Developer', async ({ page }) => {
    await page.goto('/extensions?testmode=1&ii_bypass=1');
    await signOut(page);
    await signInAtTheBar(page);
    expect(path(page)).toBe('/extensions');
    await topbar(page).locator('.who').click();
    await slowly(page.getByRole('heading', { name: 'Developer', exact: true })).toBeVisible();
  });

  test('signing in at the top of the landing page opens Developer, and in its catalog it does not', async ({ page }) => {
    await page.goto('/?testmode=1&ii_bypass=1');
    await slowly(landing(page).getByRole('link', { name: 'Developer' })).toHaveAttribute('href', '/developer');
    expect(path(page)).toBe('/');

    await page.mouse.wheel(0, 900);
    await slowly(topbar(page)).toHaveClass(/revealed/);
    await signOut(page);
    await signInAtTheBar(page);
    expect(path(page)).toBe('/');

    await signOut(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await slowly(landing(page)).not.toHaveClass(/hidden/);
    await pressUnderTestBanner(landing(page), 'Sign in');
    await slowly(page.getByRole('heading', { name: 'Developer', exact: true })).toBeVisible();
    expect(path(page)).toBe('/developer');

    await page.goBack();
    await slowly(landing(page).getByRole('link', { name: 'Developer' })).toBeVisible();
    expect(path(page)).toBe('/');
  });

  test('a sign-in that ends after leaving the landing page does not move you', async ({ page }) => {
    let finishSignIn = () => {};
    const held = new Promise<void>((resolve) => (finishSignIn = resolve));
    await page.route('**/@icp-sdk_core_identity.js*', async (route) => {
      await held;
      await route.continue();
    });
    await page.goto('/?testmode=1&ii_bypass=1');
    await pressUnderTestBanner(landing(page), 'Sign in');
    await landing(page).getByRole('link', { name: 'What is this?' }).dispatchEvent('click');
    await page.waitForURL('**/about');
    await slowly(topbar(page).locator('.who')).toHaveCount(0);
    finishSignIn();
    await slowly(topbar(page).locator('.who')).toBeVisible();
    await page.waitForTimeout(500);
    expect(path(page)).toBe('/about');
  });

  test('while signing in a second click does nothing, and a cancelled sign-in stays on the landing page', async ({ page, context }) => {
    const answersHandshake = `<script>asked = 0; onmessage = ({ data, source }) => data.method === 'icrc29_status' ?
      source.postMessage({ jsonrpc: '2.0', id: data.id, result: 'ready' }, '*') : asked++</script>`;
    await context.route('https://id.ai/**', (route) => route.fulfill({ contentType: 'text/html', body: answersHandshake }));
    await page.goto('/');
    const opened = page.waitForEvent('popup');
    const cancelled = page.waitForEvent('console', (m) => m.text().startsWith('II login failed'));
    await landing(page).getByRole('button', { name: 'Sign in' }).click();
    const popup = await opened;
    for (const where of [landing(page), topbar(page)]) {
      const icon = where.getByRole('button', { name: 'Signing in…', includeHidden: true });
      await expect(icon).toHaveAttribute('aria-busy', 'true');
      await icon.dispatchEvent('click');
    }
    await popup.waitForTimeout(1500);
    expect(await popup.evaluate('asked')).toBe(1);
    await popup.close();
    await cancelled;
    await page.waitForTimeout(500);
    expect(path(page)).toBe('/');
    await expect(landing(page).getByRole('button', { name: 'Sign in' })).toBeVisible();
  });
});
