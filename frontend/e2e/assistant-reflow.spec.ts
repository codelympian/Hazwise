import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

/**
 * WCAG 1.4.10 Reflow: at 320 px the assistant page must not scroll sideways. A long
 * conversation title once widened the whole page there (found in the Phase 9 audit):
 * the single grid column below `lg` grew to the title's unwrapped width.
 *
 * Layout can't be measured in jsdom, so this runs in the browser. The conversation is
 * created through the API with a title and no question, so no LLM is called.
 */

const API = process.env.E2E_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const PASSWORD = randomUUID();

test("the assistant page reflows at 320 px with a long conversation title", async ({ browser, request }) => {
  const run = `${Date.now()}-${randomUUID().slice(0, 8)}`;
  const email = `reflow-${run}@e2e.example`;
  const registered = await request.post(`${API}/auth/register`, {
    data: { org_name: `E2E reflow ${run}`, full_name: `E2E reflow ${run}`, email, password: PASSWORD },
  });
  expect(registered.status(), await registered.text()).toBe(201);
  const { csrf_token } = (await registered.json()) as { csrf_token: string };
  const title = "What are the gas testing requirements before confined space entry at the tank farm?";
  const created = await request.post(`${API}/conversations`, {
    headers: { "X-CSRF-Token": csrf_token },
    data: { title },
  });
  expect(created.status(), await created.text()).toBe(201);

  const page = await (await browser.newContext({ viewport: { width: 320, height: 800 } })).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await expect(page).not.toHaveURL(/\/login/);

  await page.goto("/assistant");
  await expect(page.getByRole("link", { name: new RegExp(title.slice(0, 30)) })).toBeVisible();
  const [scrollWidth, clientWidth] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    document.documentElement.clientWidth,
  ]);
  expect(scrollWidth, "the page scrolls sideways at 320 px").toBeLessThanOrEqual(clientWidth);
});
