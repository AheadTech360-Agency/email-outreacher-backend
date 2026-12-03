// specs/007-warm-while-sending: a sending mailbox's "Keep warming while sending" switch, its capacity lines and badge.
// Blocks run in order.
import { expect, test } from "@playwright/test"
import { MANAGER, SALES, SENDER, api, connectedMailbox, harnessEnv, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

const WARM1 = "warm1@coldbrew.test"

test.beforeAll(async () => {
  const workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  const env = harnessEnv()
  const c = await api(MANAGER, workspaceId)
  const pw = env.HARNESS_MAILBOX_PASSWORD
  const made = (await c.post("/senders", {
    fromEmail: WARM1, provider: "custom", smtpHost: "127.0.0.1", smtpPort: 3465, smtpSecurity: "ssl", smtpUsername: WARM1, smtpPassword: pw,
    imapHost: "127.0.0.1", imapPort: 3993, imapSecurity: "ssl", imapUsername: WARM1, imapPassword: pw, pool: "warming",
  })) as { id: string }
  expect(((await c.post(`/senders/${made.id}/test`)) as { ok: boolean }).ok).toBe(true)
})

test("a manager turns on warming for a sending mailbox: the badge, three capacity lines and the Warm-up tab", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/senders")
  const row = page.locator("li", { has: page.getByRole("button", { name: `Open ${SENDER}` }) }) // not the toast, which names it too
  await expect(row).not.toContainText("Warming too") // off by default
  await page.getByRole("button", { name: `Open ${SENDER}` }).click()
  const panel = page.getByRole("dialog", { name: SENDER })
  await expect(panel.getByText("0 of 30 sent today")).toBeVisible() // Phase 5's view while it's off
  const toggle = panel.getByRole("switch", { name: "Keep warming while sending" })
  await expect(toggle).not.toBeChecked()
  await toggle.click()
  await expect(toggle).toBeChecked()
  const lines = panel.getByRole("group", { name: "Capacity lines" })
  await expect(lines).toContainText("Warm-up")
  await expect(lines).toContainText("0 of 10") // its full warm-up target from day one (no ramp)
  await expect(lines).toContainText("Campaigns")
  await expect(lines).toContainText("0 of 30")
  await expect(lines).toContainText("Total")
  await expect(lines).toContainText("0 of 40")
  await expect(panel.getByRole("tab", { name: "Warm-up" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(row).toContainText("Warming too")
  await expect(page.getByRole("region", { name: "Sending capacity today" }).getByRole("group", { name: "Warm-up today" })).toContainText("of 10")
})

test("Sales sees the switch but can't change it", async ({ page }) => {
  await signIn(page, SALES)
  await page.goto("/config/senders")
  await page.getByRole("button", { name: `Open ${SENDER}` }).click()
  const toggle = page.getByRole("dialog", { name: SENDER }).getByRole("switch", { name: "Keep warming while sending" })
  await expect(toggle).toBeChecked()
  await expect(toggle).toBeDisabled()
})
