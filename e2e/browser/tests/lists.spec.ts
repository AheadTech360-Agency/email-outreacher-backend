// specs/002-sending-rules US2: the Lists page (bounce list and blacklist) for managers and for Sales.
import { expect, test } from "@playwright/test"
import { MANAGER, SALES, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

test.beforeAll(() => {
  resetHarness()
})

test("a manager adds a domain to the blacklist and removes it again", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/lists")
  await page.getByRole("tab", { name: "Blacklist" }).click()
  // The seed's do-not-contact entry, made outside the sending dashboard, is on the same list.
  await expect(page.getByText("blocked.test", { exact: true })).toBeVisible()

  const panel = page.getByRole("tabpanel", { name: "Blacklist" })
  await panel.getByRole("combobox", { name: "Type" }).click()
  await page.getByRole("option", { name: "Domain" }).click()
  await panel.getByLabel("Domain", { exact: true }).fill("blocked.example")
  await panel.getByRole("button", { name: "Add to the blacklist" }).click()
  await expect(panel.getByText("blocked.example", { exact: true })).toBeVisible()

  await panel.getByRole("button", { name: "Remove blocked.example from the blacklist" }).click()
  await page.getByRole("button", { name: "Remove blocked.example" }).click()
  await expect(panel.getByText("blocked.example", { exact: true })).toHaveCount(0)
})

test("Sales see both lists but have no add or remove controls", async ({ page }) => {
  await signIn(page, SALES)
  await page.goto("/config/lists")
  await expect(page.getByRole("tab", { name: "Bounce list" })).toBeVisible()
  await expect(page.getByRole("button", { name: "Add to the bounce list" })).toHaveCount(0)
  await page.getByRole("tab", { name: "Blacklist" }).click()
  await expect(page.getByText("blocked.test", { exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "Add to the blacklist" })).toHaveCount(0)
  await expect(page.getByRole("button", { name: /^Remove / })).toHaveCount(0)
})
