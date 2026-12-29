import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";
import { licenseRequestMailto } from "./contact.ts";

const here = dirname(fileURLToPath(import.meta.url));

function loadLocale(name: string) {
  return JSON.parse(readFileSync(join(here, "i18n/locales", name), "utf-8"));
}

/** Every text's path, a list counted by its length: a language that misses one falls back to English. */
function keysOf(node: any, path = ""): string[] {
  assert.ok(node, `${path} is empty`);
  if (typeof node !== "object") return [path];
  return Object.keys(node).flatMap((key) => keysOf(node[key], `${path}.${key}`)).sort();
}

const LOCALES = ["en.json", "es.json", "de.json", "fr.json", "it.json", "zh-CN.json"];

describe("marketplace about copy", () => {
  for (const file of LOCALES) {
    it(`${file} recycles landing sections and drops hero chips`, () => {
      const loc = loadLocale(file);
      assert.equal(loc.landing.product_name, "Realms GOS");
      assert.ok(loc.landing.pitch);
      assert.ok(loc.landing.cta_launch);
      assert.ok(loc.landing.cta_about);
      assert.ok(loc.landing.cta_what);
      assert.ok(loc.landing.cta_browse);
      assert.ok(loc.landing.credit);
      assert.ok(loc.landing.scroll_hint);
      assert.ok(loc.landing.what_is_this);
      assert.equal(loc.landing.badge_env, undefined);
      assert.equal(loc.landing.badge_version, undefined);
      assert.ok(loc.nav.about);
      assert.ok(loc.footer.contact);
      assert.ok(loc.footer.build.includes("{version}"));
      assert.equal(loc.about.product_name, "Realms GOS");
      assert.ok(loc.about.hero.title);
      assert.deepEqual(keysOf(loc.about), keysOf(loadLocale("en.json").about));
      assert.equal(loc.about.mission.learnMoreUrl, "https://smartsocialcontracts.org");
      assert.ok(loc.about.explainer.greeting.includes("Ashoka"));
      assert.ok(loc.about.explainer.suggestions.gos);
      assert.ok(loc.about.explainer.suggestions.ssc);
      assert.ok(loc.about.explainer.suggestions.who);
      assert.ok(loc.about.explainer.suggestions.try);
    });
  }

  it("publishes contact@realmsgos.org on the home page, about page, and footer", () => {
    const contact = readFileSync(join(here, "contact.ts"), "utf-8");
    assert.match(contact, /contact@realmsgos\.org/);
    const layout = readFileSync(join(here, "../routes/+layout.svelte"), "utf-8");
    const about = readFileSync(join(here, "../routes/about/+page.svelte"), "utf-8");
    const home = readFileSync(join(here, "../routes/+page.svelte"), "utf-8");
    assert.match(layout, /CONTACT_MAILTO/);
    assert.match(layout, /id="contact"/);
    assert.match(layout, /ti-mail/);
    assert.match(layout, /social casals/);
    assert.equal(about.includes("AboutExplainer"), false);
    assert.equal(home.includes("CONTACT_MAILTO"), false);
    assert.equal(layout.includes("support@realmsgos.org"), false);
  });

  it("English home CTA is Launch your realm", () => {
    assert.equal(loadLocale("en.json").landing.cta_launch, "Launch your realm");
    assert.notEqual(loadLocale("en.json").landing.cta_launch, "Launch a realm");
    assert.equal(loadLocale("en.json").landing.cta_what, "What is it?");
    assert.equal(loadLocale("en.json").landing.cta_browse, "Browse marketplace");
  });

  it("asks for a developer license by email, without naming the team", () => {
    const url = new URL(licenseRequestMailto("2vxsx-fae"));
    assert.equal(url.pathname, "contact@realmsgos.org");
    assert.equal(url.searchParams.get("subject"), "Developer license request");
    assert.equal(url.searchParams.get("body"), "Principal: 2vxsx-fae");
    const page = readFileSync(join(here, "../routes/(account)/developer/+page.svelte"), "utf-8");
    assert.match(page, /developer\.request_license'\)\}\s*<a [^>]*licenseRequestMailto\([\s\S]*\{:else\}[\s\S]*developer\.per_month/);
    assert.equal(page.split("developer.per_month").length, 2);
    assert.match(loadLocale("en.json").developer.license_grants, /^With your license you can publish/);
    for (const file of LOCALES) {
      const { developer, detail } = loadLocale(file);
      assert.ok(detail.audit_requested, file);
      assert.doesNotMatch(detail.audit_requested, /Smart Social Contracts/, file);
      assert.ok(developer.request_license, file);
      assert.equal(developer.license_by_admin, undefined, file);
      for (const key of ["benefit_1", "benefit_2", "benefit_3", "license_grants"]) {
        assert.ok(developer[key], `${file} ${key}`);
        assert.doesNotMatch(developer[key], /Smart Social Contracts/, `${file} ${key}`);
      }
    }
  });
});
