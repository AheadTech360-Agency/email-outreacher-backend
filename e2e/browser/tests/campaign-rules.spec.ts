// specs/002-sending-rules: a campaign's rules on the dashboard are saved and come back after a reload.
import { expect, test } from "@playwright/test"
import { MANAGER, connectedMailbox, resetHarness, signIn } from "./helpers"

let workspaceId = ""

test.beforeAll(async () => {
  workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
})

test("stop rules: company stop and stop-on-reply can be turned off, and stay off", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/campaigns/new")
  await page.getByLabel("Campaign name").fill("E2E rules campaign")

  const company = page.getByRole("switch", { name: "Stop the rest of the company when a lead replies" })
  const onReply = page.getByRole("switch", { name: "Stop on reply" })
  await expect(company).toBeChecked() // a new campaign's default
  await expect(onReply).toBeChecked()
  await company.click()
  await onReply.click()
  await page.getByRole("button", { name: "Create campaign" }).click()
  await expect(page).toHaveURL(/\/config\/campaigns\/[0-9a-f-]{36}$/)

  await page.reload()
  await expect(page.getByRole("switch", { name: "Stop the rest of the company when a lead replies" })).not.toBeChecked()
  await expect(page.getByRole("switch", { name: "Stop on reply" })).not.toBeChecked()
  await expect(page.getByRole("switch", { name: "Stop on bounce" })).toBeChecked()
})

test("schedule and limits: a day off, a send delay and a daily limit are saved, with the capacity they allow", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/campaigns/new")
  await page.getByLabel("Campaign name").fill("E2E limits campaign")
  const saturday = page.getByRole("switch", { name: "Send on Saturday" })
  await expect(saturday).toBeChecked() // the default: Monday to Saturday
  await saturday.click()
  await page.getByLabel("Daily campaign limit").fill("25")
  await page.getByLabel("Send delay, shortest (minutes)").fill("30")
  await page.getByLabel("Send delay, longest (minutes)").fill("40")
  await page.getByRole("button", { name: "Create campaign" }).click()
  await expect(page).toHaveURL(/\/config\/campaigns\/[0-9a-f-]{36}$/)

  await page.reload()
  await expect(page.getByRole("switch", { name: "Send on Saturday" })).not.toBeChecked()
  await expect(page.getByRole("switch", { name: "Send on Friday" })).toBeChecked()
  await expect(page.getByLabel("Daily campaign limit")).toHaveValue("25")
  await expect(page.getByLabel("Send delay, shortest (minutes)")).toHaveValue("30")
  await expect(page.getByLabel("Send delay, longest (minutes)")).toHaveValue("40")
  // 8 hours (09:00–17:00) over an average delay of 35 minutes: 13 per inbox, one inbox.
  await expect(page.getByTestId("capacity")).toContainText("about 13 per inbox per day over a 8h window (1 inbox)")
})
