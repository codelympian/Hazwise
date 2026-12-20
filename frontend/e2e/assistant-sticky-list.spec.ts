import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

/**
 * Between the `lg` and `xl` breakpoints (1024-1279 px, which includes a 1440 px screen at
 * 125% scaling) the assistant grid has two columns and the Evidence panel sits below the
 * conversation. The conversation list is sticky, and a sticky grid item sticks within the
 * whole grid, so the list once stayed pinned over the Evidence panel when you scrolled
 * down to it.
 *
 * Layout can't be measured in jsdom, so this runs in the browser. The conversations are
 * created through the API with a title and no question, so no LLM is called.
 */

const API = process.env.E2E_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const PASSWORD = randomUUID();

test("the sticky conversation list never covers the Evidence panel at 1152 px", async ({ browser, request }) => {
  const run = `${Date.now()}-${randomUUID().slice(0, 8)}`;
  const email = `sticky-${run}@e2e.example`;
  const registered = await request.post(`${API}/auth/register`, {
    data: { org_name: `E2E sticky ${run}`, full_name: `E2E sticky ${run}`, email, password: PASSWORD },
  });
  expect(registered.status(), await registered.text()).toBe(201);
  const { csrf_token } = (await registered.json()) as { csrf_token: string };
  // Enough conversations to make the list taller than the window.
  for (let i = 1; i <= 15; i++) {
    const created = await request.post(`${API}/conversations`, {
      headers: { "X-CSRF-Token": csrf_token },
      data: { title: `Sticky list check ${i}` },
    });
    expect(created.status(), await created.text()).toBe(201);
  }

  const page = await (await browser.newContext({ viewport: { width: 1152, height: 720 } })).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await expect(page).not.toHaveURL(/\/login/);

  await page.goto("/assistant");
  await expect(page.getByRole("link", { name: /Sticky list check 15/ })).toBeVisible();
  const evidence = page.getByRole("complementary", { name: "Evidence" });
  await evidence.scrollIntoViewIfNeeded();

  const list = await page.getByRole("navigation", { name: "Conversations" }).boundingBox();
  const panel = await evidence.boundingBox();
  expect(list && panel, "both regions are on the page").toBeTruthy();
  const overlaps =
    list!.x < panel!.x + panel!.width &&
    panel!.x < list!.x + list!.width &&
    list!.y < panel!.y + panel!.height &&
    panel!.y < list!.y + list!.height;
  expect(overlaps, `conversation list ${JSON.stringify(list)} covers Evidence ${JSON.stringify(panel)}`).toBe(false);
});
