import { randomUUID } from "node:crypto";

import { type APIRequestContext, type Browser, expect, type Page, test } from "@playwright/test";

/**
 * Spec §13: log in → create a job → run the analysis → review → save. Runs against the
 * full stack with the mock LLM (ADR-061): an engineer creates and runs the assessment,
 * a reviewer (four eyes, ADR-060) decides every finding and signs off, and the audit
 * trail shows the review.
 *
 * Each run registers its own organization (which seeds the risk rules, as for any new
 * org) and adds an engineer and a reviewer to it, so nothing it creates appears in the
 * demo org of a local database. Assessments are records with an audit trail and cannot
 * be deleted, so the run is isolated rather than cleaned up.
 */

const API = process.env.E2E_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const PASSWORD = randomUUID(); // a throwaway login for this run's users only

type Person = { email: string; name: string };

/** A new org for this run: an admin registers it, then adds the engineer and reviewer. */
async function freshOrg(request: APIRequestContext): Promise<{ engineer: Person; reviewer: Person }> {
  const run = `${Date.now()}-${randomUUID().slice(0, 8)}`;
  const person = (role: string): Person => ({ email: `${role}-${run}@e2e.example`, name: `E2E ${role} ${run}` });
  const admin = person("admin");
  const engineer = person("engineer");
  const reviewer = person("reviewer");

  const registered = await request.post(`${API}/auth/register`, {
    data: { org_name: `E2E run ${run}`, full_name: admin.name, email: admin.email, password: PASSWORD },
  });
  expect(registered.status(), await registered.text()).toBe(201);
  const { csrf_token } = (await registered.json()) as { csrf_token: string };

  for (const [user, role] of [
    [engineer, "engineer"],
    [reviewer, "reviewer"],
  ] as const) {
    const created = await request.post(`${API}/users`, {
      headers: { "X-CSRF-Token": csrf_token },
      data: { full_name: user.name, email: user.email, password: PASSWORD, role },
    });
    expect(created.status(), await created.text()).toBe(201);
  }
  return { engineer, reviewer };
}

async function signIn(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await expect(page).not.toHaveURL(/\/login/);
  return page;
}

const disclaimer = (page: Page) => expect(page.getByText("Decision support only")).toBeVisible();

test("an engineer runs a job risk analysis and a reviewer signs it off", async ({ browser, playwright }) => {
  const api = await playwright.request.newContext();
  const { engineer: ENGINEER, reviewer: REVIEWER } = await freshOrg(api);
  await api.dispose();
  const title = "Valve change on fuel line 3";

  // ------------------------------------------------------------ engineer
  const engineer = await signIn(browser, ENGINEER.email);
  await engineer.goto("/jobs");
  await disclaimer(engineer);
  await engineer.getByRole("link", { name: "New assessment" }).click();

  await engineer.getByLabel(/Job title/).fill(title);
  await engineer.getByLabel("Site or area").fill("Tank farm B");
  await engineer.getByRole("button", { name: "Create and add activities" }).click();
  await expect(engineer).toHaveURL(/\/jobs\/[0-9a-f-]+\?step=activities/);
  const jobUrl = engineer.url().split("?")[0];
  await disclaimer(engineer);

  // Two activities in the same zone with no time window: the hot work / fuel transfer
  // rule fires, with the time overlap assumed.
  const text = engineer.getByLabel("What is being done");
  const zone = engineer.getByLabel("Zone");
  await text.nth(0).fill("Hot work");
  await zone.nth(0).fill("Tank farm B");
  await engineer.getByRole("button", { name: "Add activity" }).click();
  await text.nth(1).fill("Fuel transfer");
  await zone.nth(1).fill("Tank farm B");
  await engineer.getByRole("button", { name: "Save", exact: true }).click();

  // Each line is matched to the catalogue; the engineer confirms both matches.
  const confirm = engineer.getByRole("checkbox", { name: "This match is right" });
  await expect(confirm).toHaveCount(2);
  for (const box of await confirm.all()) await box.check();
  await engineer.getByRole("button", { name: "Save and continue" }).click();
  await expect(engineer.getByRole("heading", { name: /Step 3 of 7/ })).toBeVisible();

  await engineer.getByRole("button", { name: "Add permit" }).click();
  await engineer.getByLabel("Permit 1 type").fill("Hot work permit");
  await engineer.getByRole("button", { name: "Save and continue" }).click();
  await expect(engineer.getByRole("heading", { name: /Step 4 of 7/ })).toBeVisible();

  await engineer.getByRole("button", { name: "Run analysis" }).click();
  await engineer.getByRole("button", { name: "See the findings" }).click({ timeout: 120_000 });

  // Highest risk first: the rule finding, scored by the matrix; the AI suggestion is labelled.
  const first = engineer.getByRole("article").first();
  await expect(first.getByRole("heading", { level: 3 })).toHaveText("Hot work near fuel or flammable transfer");
  await expect(first.getByText("High").first()).toBeVisible();
  await expect(engineer.getByText("AI-suggested").first()).toBeVisible();
  await disclaimer(engineer);

  await engineer.goto(`${jobUrl}?step=review`);
  await engineer.getByRole("button", { name: "Submit for review" }).click();
  await expect(engineer.getByText(/Submitted and waiting for review/)).toBeVisible();
  // Four eyes: the author gets no review controls.
  await expect(engineer.getByRole("button", { name: /^Accept$/ })).toHaveCount(0);

  // ------------------------------------------------------------ reviewer
  const reviewer = await signIn(browser, REVIEWER.email);
  await reviewer.goto(`${jobUrl}?step=review`);
  await disclaimer(reviewer);

  // Reject the AI suggestion with a reason, accept the rest.
  const suggestion = reviewer.getByRole("article").filter({ hasText: "AI-suggested" }).first();
  await suggestion.getByRole("button", { name: "Reject" }).click();
  await suggestion.getByLabel(/Why reject it/).fill("Not relevant to this job (e2e).");
  await suggestion.getByRole("button", { name: "Reject finding" }).click();
  await expect(suggestion.getByText("Rejected", { exact: true })).toBeVisible();

  const accept = reviewer.getByRole("button", { name: /^Accept$/ });
  for (let left = await accept.count(); left > 0; left--) {
    await accept.first().click();
    await expect(accept).toHaveCount(left - 1);
  }
  await expect(reviewer.getByText("Every finding has a decision. You can sign off below.")).toBeVisible();

  await reviewer.getByLabel("Sign-off note (optional)").fill("Reviewed with the permit holder (e2e).");
  await reviewer.getByRole("button", { name: "Sign off assessment" }).click();
  await expect(reviewer.getByText(`Signed off by ${REVIEWER.name}`)).toBeVisible();

  // The audit trail shows the review: who submitted, who rejected and why, who signed off.
  const trail = reviewer.getByRole("region", { name: "Audit trail" });
  await expect(trail).toContainText(`${ENGINEER.name}: Submitted for review`);
  await expect(trail).toContainText("Rejected the finding");
  await expect(trail).toContainText("Not relevant to this job (e2e).");
  await expect(trail).toContainText(`${REVIEWER.name}: Signed off: Reviewed with the permit holder (e2e).`);

  // The history lists it as reviewed.
  await reviewer.goto("/jobs");
  const row = reviewer.getByRole("row").filter({ hasText: title });
  await expect(row.getByText("Reviewed", { exact: true })).toBeVisible();
});
