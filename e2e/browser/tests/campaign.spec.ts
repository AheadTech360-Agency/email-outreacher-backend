// US5 scenarios 3–4: Management creates a campaign, adds the seed leads, starts it, and sees the sends on Activity.
import { expect, test } from "@playwright/test"
import { MANAGER, connectedMailbox, harness, resetHarness, signIn } from "./helpers"

let workspaceId = ""

test.beforeAll(async () => {
  workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
})

test("a campaign is created, filled with leads, started, and its sends show on Activity", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/campaigns/new")
  await page.getByLabel("Campaign name").fill("E2E browser campaign")
  await page.getByRole("button", { name: "Create campaign" }).click()
  await expect(page).toHaveURL(/\/config\/campaigns\/[0-9a-f-]{36}$/)

  await page.getByRole("button", { name: "Add leads" }).first().click()
  const dialog = page.getByRole("dialog", { name: "Add leads" })
  await expect(dialog.getByText("lead1@leads.test")).toBeVisible()
  await dialog.getByRole("checkbox", { name: "Select every lead shown" }).click()
  await dialog.getByRole("button", { name: /^Add \d+ leads?$/ }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText("lead1@leads.test")).toBeVisible()

  await page.getByRole("button", { name: "Start" }).click()
  await expect(page.getByText(/Running/).first()).toBeVisible()

  // The scheduler, at the first due send (the harness's test clock).
  const summary = harness("tick", "send", "--due")
  expect(summary.sent).toBe(1)

  await page.goto("/config/activity")
  await expect(page.getByText("Sent").first()).toBeVisible()
  // The first due send can be to any seeded lead (leads.test, acme.test, gmail.com…): not the signed-in coldbrew.test user.
  await expect(page.getByText(/@(leads\.test|acme\.test|gmail\.com|bounce\.test|later\.test)/).first()).toBeVisible()
})
