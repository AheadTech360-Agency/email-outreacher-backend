// specs/002-sending-rules US7: a campaign whose mailbox disconnected shows it in "Needs attention" and on the list;
// a running campaign's editor is locked except its name.
import { expect, test } from "@playwright/test"
import { MANAGER, SENDER, api, connectedMailbox, resetHarness, signIn } from "./helpers"

let campaignId = ""

test.describe.configure({ mode: "serial" })

test.beforeAll(async () => {
  const workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  const c = await api(MANAGER, workspaceId)
  const campaign = (await c.post("/campaigns", {
    name: "E2E attention", channel: "email",
    schedule: { timezone: "UTC", start: "00:00", end: "23:59", days: [1, 2, 3, 4, 5, 6, 7] },
    steps: [{ delayDays: 0, action: "email", threadMode: "new", subject: "{{email1Subject}}", body: "{{email1Body}}" }],
  })) as { id: string }
  campaignId = campaign.id
  const leads = (await c.get(`/campaigns/${campaignId}/candidates?q=lead1`)) as { id: string; email: string }[]
  await c.post(`/campaigns/${campaignId}/enrollments`, { leadIds: [leads.find((l) => l.email === "lead1@leads.test")!.id] })
  await c.patch(`/campaigns/${campaignId}/status`, { status: "active" })
  // The mailbox's password changes, and its connection test fails: it's disconnected.
  const senders = (await c.get("/senders")) as Record<string, unknown>[]
  const s = senders.find((x) => x.fromEmail === SENDER)!
  const keep = ["label", "fromName", "fromEmail", "provider", "personaId", "smtpHost", "smtpPort", "smtpSecurity", "smtpUsername",
    "imapHost", "imapPort", "imapSecurity", "imapUsername", "dailyLimit", "pool", "warmupDailyTarget", "warmupReplyPercent"]
  const body = Object.fromEntries(keep.map((k) => [k, s[k]]))
  await c.put(`/senders/${s.id}`, { ...body, smtpPassword: "not-the-password", imapPassword: "not-the-password" })
  const tested = (await c.post(`/senders/${s.id}/test`)) as { ok: boolean }
  expect(tested.ok).toBe(false)
})

test("a disconnected mailbox shows on the list and in Needs attention", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/campaigns")
  await expect(page.getByText("1 needs attention")).toBeVisible()
  await page.goto(`/config/campaigns/${campaignId}`)
  await page.getByRole("tab", { name: /Needs attention/ }).click()
  await expect(page.getByRole("heading", { name: "Needs attention" })).toBeVisible()
  await expect(page.getByText(`${SENDER} is disconnected`)).toBeVisible()
})

test("a running campaign's editor is locked except its name", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto(`/config/campaigns/${campaignId}`)
  await page.getByRole("tab", { name: "Emails" }).click()
  await expect(page.getByText("Pause it to edit steps, settings, inboxes, or variables.")).toBeVisible()
  await expect(page.getByLabel("Text of email 1")).toBeDisabled()
  await expect(page.getByRole("switch", { name: "Stop on reply" })).toBeDisabled()
  await expect(page.getByLabel("Campaign name")).toBeEnabled()
})
