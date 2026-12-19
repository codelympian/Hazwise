import { randomUUID } from "node:crypto";

import { type APIRequestContext, expect, test } from "@playwright/test";

/**
 * Forgot password (ADR-091), end to end: the sign-in page's link → ask for an email →
 * the worker sends it through SMTP to Mailpit → open the link → choose a new password →
 * sign in with it. Needs Mailpit (`docker compose up`, or the e2e job's service).
 */

const API = process.env.E2E_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const MAILPIT = process.env.E2E_MAILPIT_URL ?? "http://localhost:8025";

type MailpitSearch = { messages: { ID: string }[] };
type MailpitMessage = { Text: string };

/** The reset link from the newest email to `email`, waiting for the worker to send it. */
async function resetLinkFor(request: APIRequestContext, email: string): Promise<string> {
  let link = "";
  await expect
    .poll(
      async () => {
        const search = await request.get(`${MAILPIT}/api/v1/search`, { params: { query: `to:"${email}"` } });
        const { messages } = (await search.json()) as MailpitSearch;
        if (messages.length === 0) return "";
        const message = (await (await request.get(`${MAILPIT}/api/v1/message/${messages[0].ID}`)).json()) as MailpitMessage;
        link = message.Text.match(/\S+\/reset-password#token=\S+/)?.[0] ?? "";
        return link;
      },
      { timeout: 60_000, message: `a reset email to ${email} in Mailpit` },
    )
    .not.toBe("");
  return link;
}

test("a forgotten password is reset from the emailed link", async ({ page, playwright }) => {
  const run = `${Date.now()}-${randomUUID().slice(0, 8)}`;
  const email = `reset-${run}@e2e.example`;
  const oldPassword = randomUUID();
  const newPassword = randomUUID();

  const api = await playwright.request.newContext();
  const registered = await api.post(`${API}/auth/register`, {
    data: { org_name: `E2E reset ${run}`, full_name: `E2E reset ${run}`, email, password: oldPassword },
  });
  expect(registered.status(), await registered.text()).toBe(201);

  await page.goto("/login");
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await expect(page).toHaveURL(/\/forgot-password$/);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  // By text: with the mock LLM the "Mock mode" banner is a status too.
  await expect(page.getByRole("status").filter({ hasText: `If an account exists for ${email}` })).toBeVisible();

  const link = await resetLinkFor(api, email);
  await api.dispose();
  await page.goto(link);
  await page.getByLabel("New password", { exact: true }).fill(newPassword);
  await page.getByLabel("Confirm new password").fill(newPassword);
  await page.getByRole("button", { name: "Reset password" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Your password has been changed" })).toBeVisible();

  // The link works once: opening it again and submitting is refused. (Via a blank page:
  // going to the URL already open, fragment included, wouldn't reload the page.)
  await page.goto("about:blank");
  await page.goto(link);
  await page.getByLabel("New password", { exact: true }).fill(randomUUID());
  await page.getByLabel("Confirm new password").fill(await page.getByLabel("New password", { exact: true }).inputValue());
  await page.getByRole("button", { name: "Reset password" }).click();
  await expect(page.getByText(/This reset link is invalid or has expired/)).toBeVisible();

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(newPassword);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/overview/);
});
