import { expect, expectNoOverflow, screenshots, test } from "./helpers";

// The privacy link the bot posts in meeting chat (`ANDAI_PRIVACY_NOTICE_URL`, empty = this page) is
// opened by meeting participants who have no account: the page must answer signed out, with no
// sign-in redirect and without calling andai-core.

test("the privacy notice is public: signed out, no redirect, no API call", async ({ page, request }, testInfo) => {
  const direct = await request.get("/privacy", { maxRedirects: 0 });
  expect(direct.status()).toBe(200);

  const apiCalls: string[] = [];
  page.on("request", (req) => {
    if (new URL(req.url()).pathname.startsWith("/api/")) apiCalls.push(req.url());
  });

  const response = await page.goto("/privacy");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveURL(/\/privacy$/);
  expect(await page.context().cookies()).toEqual([]);

  await expect(page.getByRole("heading", { level: 1, name: "Privacy notice" })).toBeVisible();
  await expect(page.getByText("Draft — pending review")).toBeVisible();
  await expect(page.getByText("munshi.ai (recording)").first()).toBeVisible();
  await expect(page.getByTestId("privacy-contact")).toContainText("Contact the operator of this deployment");
  await expect(page.getByRole("link", { name: /sign in/i })).toHaveCount(0);

  await expectNoOverflow(page);
  await screenshots(page, "privacy", testInfo);
  expect(apiCalls).toEqual([]);
});
