/**
 * The bar at the top: on every page of the demo with Privacy, Terms and Report links (CLFO requirement 1), one line on
 * staging, none on production, test and a local run. The footer links the legal pages everywhere, production's own on
 * production. Its one button hides it until the tab is closed; it must never disappear for good. The spec runs on
 * localhost and is the demo by the marker the demo's sheet writes into /canister_ids.js, unless a test says otherwise.
 */

import { expect, test, type BrowserContext, type Page } from '@playwright/test';

/** Be this environment, as `/canister_ids.js` would say. The last call wins. */
const serveAs = (context: BrowserContext, environment: string) =>
  context.addInitScript((env) => {
    (globalThis as any).__CANISTER_IDS = { gos_environment: env };
  }, environment);

const notice = (page: Page) => page.getByRole('region', { name: 'Demo', exact: true });
const BODY = /Simulated data, play money\. Nothing here is a real public service/;

test.describe('the bar at the top', () => {
  test.beforeEach(({ context }) => serveAs(context, 'demo'));

  test("gives way on staging to staging's own line, with no demo text", async ({ page, context }) => {
    await serveAs(context, 'staging');
    await page.goto('/extensions');
    const n = page.getByRole('region', { name: 'Staging', exact: true });
    await expect(n).toHaveText(/Staging ·\s+CAUTION:\s+Test environment/);
    await expect(n.getByRole('link')).toHaveCount(0);
    // It is at the top and the header starts below it.
    const bar = (await n.boundingBox())!;
    expect(bar.y).toBe(0);
    expect((await page.locator('.topbar').boundingBox())!.y).toBeCloseTo(bar.height, 0);
    await expect(page.getByText(BODY)).toHaveCount(0);
    await n.getByRole('button', { name: 'Hide', exact: true }).click();
    await expect(page.locator('.environment-bar')).toHaveCount(0);
  });

  for (const path of ['/', '/extensions', '/codices', '/about', '/upload']) {
    test(`is on ${path} with its legal links`, async ({ page }) => {
      await page.goto(path);
      const n = notice(page);
      await expect(n).toBeVisible();
      await expect(n.getByText(BODY)).toBeVisible();
      await expect(n).toHaveText(/Demo ·\s+CAUTION:\s+Simulated data/);
      await expect(n.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', 'https://demo.gos.earth/privacy');
      await expect(n.getByRole('link', { name: 'Terms' })).toHaveAttribute('href', 'https://demo.gos.earth/terms');
      await expect(n.getByRole('link', { name: 'Report content' })).toHaveAttribute(
        'href',
        'mailto:contact@realmsgos.org'
      );
    });
  }

  test('the footer links Privacy and Terms', async ({ page }) => {
    await page.goto('/extensions');
    const footer = page.locator('.footer-card');
    await expect(footer.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', 'https://demo.gos.earth/privacy');
    await expect(footer.getByRole('link', { name: 'Terms' })).toHaveAttribute('href', 'https://demo.gos.earth/terms');
  });

  test('hides for the visit: gone after a reload and on the next page, back in a new tab', async ({ page, context }) => {
    await page.goto('/extensions');
    const n = notice(page);
    // One button, and it takes the whole bar away.
    await expect(n.getByRole('button')).toHaveCount(1);
    await expect(n.getByRole('button', { name: 'Hide', exact: true })).toHaveAttribute('title', 'Hide this notice until you close the tab');
    await n.getByRole('button', { name: 'Hide', exact: true }).click();
    await expect(page.locator('.environment-bar')).toHaveCount(0);
    await expect(page.getByText(BODY)).toHaveCount(0);

    await page.reload();
    await expect(page.locator('.footer-card').getByRole('link', { name: 'Privacy' })).toBeVisible();
    await expect(page.locator('.environment-bar')).toHaveCount(0);
    await page.goto('/codices');
    await expect(page.locator('.footer-card').getByRole('link', { name: 'Privacy' })).toBeVisible();
    await expect(page.locator('.environment-bar')).toHaveCount(0);

    const tab = await context.newPage();
    await tab.goto('/extensions');
    await expect(notice(tab)).toBeVisible();
    await expect(notice(tab).getByText(BODY)).toBeVisible();
  });

  test('no stored value hides it', async ({ page }) => {
    await page.goto('/extensions');
    // Whatever a visitor's storage holds — the key of the old collapse toggle, or the keys with which the realm's and
    // the portal's test-mode banners dismiss themselves for good — the notice still renders.
    await page.evaluate(() => {
      localStorage.setItem('marketplaceDemoNoticeCollapsed', 'dismissed');
      localStorage.setItem('demo_banner_dismissed', 'true');
      localStorage.setItem('gos_test_mode_banner_dismissed', 'true');
      // Hiding is kept in sessionStorage only: the same key in localStorage must not hide it for good.
      localStorage.setItem('environment_bar_hidden', '1');
    });
    await page.reload();
    await expect(notice(page)).toBeVisible();
    await expect(notice(page).getByRole('link', { name: 'Report content' })).toBeVisible();
  });

  test("is not on production, whose footer links production's legal pages", async ({ page, context, baseURL }) => {
    // The same build under production's host name and without the marker, as a deploy older than it has.
    await serveAs(context, '');
    await page.route('http://realmsgos.org/**', async (route) => {
      const url = new URL(route.request().url());
      const response = await route.fetch({ url: new URL(url.pathname + url.search, baseURL).toString() });
      await route.fulfill({ response });
    });
    await page.goto('http://realmsgos.org/extensions');
    const footer = page.locator('.footer-card');
    // The links and the notice are decided in the same onMount, so once the links are there the notice is settled.
    await expect(footer.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', 'https://gos.earth/privacy');
    await expect(footer.getByRole('link', { name: 'Terms' })).toHaveAttribute('href', 'https://gos.earth/terms');
    await expect(page.locator('.environment-bar')).toHaveCount(0);
    // A font may still be on its way through the route when the test ends.
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

  test('is in Spanish for Spanish visitors', async ({ page }) => {
    await page.goto('/extensions?locale=es');
    const n = page.getByRole('region', { name: 'Demo', exact: true });
    await expect(n).toBeVisible();
    await expect(n.getByText(/Datos simulados, dinero de juego/)).toBeVisible();
    await expect(n.getByRole('button', { name: 'Ocultar', exact: true })).toBeVisible();
    await expect(n.getByRole('link', { name: 'Privacidad' })).toBeVisible();
    await expect(n.getByRole('link', { name: 'Condiciones' })).toBeVisible();
    await expect(n.getByRole('link', { name: 'Denunciar contenido' })).toBeVisible();
  });
});
