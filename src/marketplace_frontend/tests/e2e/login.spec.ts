/**
 * Signing in at the top of the landing page opens Developer; anywhere else it leaves you where you are. Runs on the dev
 * server that playwright.config.ts starts: its test sign-in, on at load, is not in a release build.
 */

import { expect as base, test, type Locator, type Page } from '@playwright/test';

test.use({ baseURL: 'http://localhost:4174', contextOptions: { reducedMotion: 'reduce' } });
// The dev server's first page takes a while.
test.describe.configure({ timeout: 60_000 });
const expect = base.configure({ timeout: 20_000 });

const topbar = (page: Page) => page.locator('.topbar');
const landing = (page: Page) => page.locator('.hero-chrome');
const path = (page: Page) => new URL(page.url()).pathname;
// Dispatched, because the test-mode banner covers the landing page's buttons.
const press = (where: Locator, name: string) => where.getByRole('button', { name }).dispatchEvent('click');
const signOut = (page: Page) => press(topbar(page), 'Sign out');
const signInAtTheBar = async (page: Page) => {
  await press(topbar(page), 'Sign in');
  await expect(topbar(page).getByRole('button', { name: 'Sign out' })).toBeVisible();
  await page.waitForTimeout(500);
};

test('signing in while browsing stays on the page, and the account button opens Developer', async ({ page }) => {
  await page.goto('/extensions?testmode=1&ii_bypass=1');
  await signOut(page);
  await signInAtTheBar(page);
  expect(path(page)).toBe('/extensions');
  await topbar(page).locator('.who').click();
  await expect(page.getByRole('heading', { name: 'Developer', exact: true })).toBeVisible();
});

test('signing in at the top of the landing page opens Developer, and in its catalog it does not', async ({ page }) => {
  await page.goto('/?testmode=1&ii_bypass=1');
  await expect(landing(page).getByRole('link', { name: 'Developer' })).toHaveAttribute('href', '/developer');
  expect(path(page)).toBe('/');

  await page.mouse.wheel(0, 900);
  await expect(topbar(page)).toHaveClass(/revealed/);
  await signOut(page);
  await signInAtTheBar(page);
  expect(path(page)).toBe('/');

  await signOut(page);
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(landing(page)).not.toHaveClass(/hidden/);
  await press(landing(page), 'Sign in');
  await expect(page.getByRole('heading', { name: 'Developer', exact: true })).toBeVisible();
  expect(path(page)).toBe('/developer');

  await page.goBack();
  await expect(landing(page).getByRole('link', { name: 'Developer' })).toBeVisible();
  expect(path(page)).toBe('/');
});

test('a cancelled sign-in stays on the landing page', async ({ page, context }) => {
  // Internet Identity's side of the handshake: only an answered window is noticed as closed within seconds.
  const body = `<script>onmessage = ({ data, source }) => data.method === 'icrc29_status' &&
    source.postMessage({ jsonrpc: '2.0', id: data.id, result: 'ready' }, '*')</script>`;
  await context.route('https://id.ai/**', (route) => route.fulfill({ contentType: 'text/html', body }));
  await page.goto('/');
  const opened = page.waitForEvent('popup');
  const cancelled = page.waitForEvent('console', (m) => m.text().startsWith('II login failed'));
  await landing(page).getByRole('button', { name: 'Sign in' }).click();
  const popup = await opened;
  await popup.waitForTimeout(1500);
  await popup.close();
  await cancelled;
  await page.waitForTimeout(500);
  expect(path(page)).toBe('/');
});
