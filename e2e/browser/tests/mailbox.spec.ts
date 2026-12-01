// US5 scenarios 2 and 5: Management adds and tests a mailbox through the form; Sales can see it but not change it.
import { expect, test } from "@playwright/test"
import { MAIL_HOST, MANAGER, SALES, SENDER, harnessEnv, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

test.beforeAll(() => {
  resetHarness()
})

test("Management adds a mailbox and its connection test passes", async ({ page }) => {
  const password = harnessEnv().HARNESS_MAILBOX_PASSWORD
  await signIn(page, MANAGER)
  await page.goto("/config/senders?add=1")
  await expect(page.getByRole("heading", { name: "Add a sending mailbox" })).toBeVisible()

  await page.getByRole("radio", { name: "Other" }).click()
  await page.locator("#fromEmail").fill(SENDER)
  await page.locator("#smtpHost").fill(MAIL_HOST)
  await page.locator("#smtpPort").fill("3465")
  await page.locator("#smtpUsername").fill(SENDER)
  await page.locator("#smtpPassword").fill(password)
  await page.locator("#imapHost").fill(MAIL_HOST)
  await page.locator("#imapPort").fill("3993")
  await page.getByRole("button", { name: "Add mailbox" }).click()

  const row = page.getByRole("button", { name: `Actions for ${SENDER}` })
  await expect(row).toBeVisible()
  await row.click()
  await page.getByRole("menuitem", { name: "Test connection" }).click()
  await expect(page.getByText(`${SENDER} is connected`)).toBeVisible()
  await expect(page.getByText("Connected", { exact: true }).first()).toBeVisible()
})

test("Sales sees the mailbox but can't add, change or delete one", async ({ page }) => {
  await signIn(page, SALES)
  await page.goto("/config/senders")
  await expect(page.getByText(SENDER).first()).toBeVisible()
  await expect(page.getByRole("button", { name: "Add a sending mailbox" })).toHaveCount(0)
  await expect(page.getByRole("button", { name: `Actions for ${SENDER}` })).toHaveCount(0)
})
