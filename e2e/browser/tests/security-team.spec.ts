// specs/008-security-team: Settings → Security, Team, API and Webhooks.
import { expect, test } from "@playwright/test"
import { MANAGER, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

const ADMIN = "admin@coldbrew.test"

test.beforeAll(() => {
  resetHarness()
})

test("Security: signing out every other session sends the other browser back to sign-in", async ({ browser }) => {
  const first = await browser.newContext()
  const second = await browser.newContext()
  const a = await first.newPage()
  const b = await second.newPage()
  await signIn(a, ADMIN)
  await signIn(b, ADMIN)
  await a.goto("/config/settings?tab=security")
  const sessions = a.getByRole("list", { name: "Sessions" }).getByRole("listitem")
  await expect(sessions.filter({ hasText: "This device" })).toHaveCount(1)
  expect(await sessions.count()).toBeGreaterThanOrEqual(2)
  await a.getByRole("button", { name: "Sign out all other sessions" }).click()
  await expect(sessions).toHaveCount(1)
  await b.goto("/config/campaigns")
  await expect(b.getByRole("button", { name: "Sign in" })).toBeVisible()
  await expect(a.getByRole("list", { name: "Sessions" })).toBeVisible() // this device is still signed in
  await first.close()
  await second.close()
})

test("Team: an admin adds a person; a manager sees the team without controls", async ({ page, browser }) => {
  const email = `pat-${Date.now()}@coldbrew.test`
  await signIn(page, ADMIN)
  await page.goto("/config/settings?tab=team")
  const add = page.getByRole("form", { name: "Add a person" })
  await add.getByLabel("Name").fill("Pat Lee")
  await add.getByLabel("Email").fill(email)
  await add.getByLabel("Role").selectOption("sales")
  await add.getByLabel("First password").fill("a-long-first-password-1")
  await add.getByRole("button", { name: "Add person" }).click()
  const row = page.getByRole("table", { name: "Team members" }).getByRole("row").filter({ hasText: email })
  await expect(row).toContainText("Invited")
  await row.getByLabel(`Role of ${email}`).selectOption("management")
  await expect(row.getByLabel(`Role of ${email}`)).toHaveValue("management")

  const other = await browser.newContext() // a manager, in another browser
  const m = await other.newPage()
  await signIn(m, MANAGER)
  await m.goto("/config/settings?tab=team")
  await expect(m.getByRole("table", { name: "Team members" })).toContainText(email)
  await expect(m.getByRole("form", { name: "Add a person" })).toHaveCount(0)
  await expect(m.getByLabel(`Role of ${email}`)).toHaveCount(0)
  await expect(m.getByRole("tab", { name: "API" })).toHaveCount(0)
  await expect(m.getByRole("tab", { name: "Webhooks" })).toHaveCount(0)
  await other.close()
})

test("Webhooks: the secret shows once; a test event is listed in the deliveries", async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto("/config/settings?tab=webhooks")
  await page.getByLabel("URL").fill("https://hooks.example.com/coldbrew")
  await page.getByRole("button", { name: "Add webhook" }).click()
  await expect(page.getByLabel("Signing secret")).toContainText("whsec_")
  const endpoint = page.getByRole("listitem", { name: "https://hooks.example.com/coldbrew" })
  await endpoint.getByRole("button", { name: "Send test" }).click()
  await expect(page.getByText("Test event queued")).toBeVisible()
  await endpoint.getByRole("button", { name: "Deliveries" }).click()
  await expect(page.getByRole("table", { name: "Deliveries to https://hooks.example.com/coldbrew" })).toContainText("test")
  await page.reload()
  await expect(page.getByLabel("Signing secret")).toHaveCount(0)
})

test("API: a key shows once, then only its first characters", async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto("/config/settings?tab=api")
  await page.getByLabel("Key name").fill("Reports")
  await page.getByRole("button", { name: "Create key" }).click()
  const key = await page.getByLabel("New API key").textContent()
  expect(key).toMatch(/^cbk_/)
  await page.reload()
  await expect(page.getByLabel("New API key")).toHaveCount(0)
  const listed = page.getByRole("list", { name: "Keys" })
  await expect(listed).toContainText("Reports")
  await expect(listed).toContainText(`${key!.slice(0, 8)}…`)
  await expect(listed).not.toContainText(key!)
})
