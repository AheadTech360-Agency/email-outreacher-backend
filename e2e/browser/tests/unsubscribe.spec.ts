// specs/002-sending-rules US3: the unsubscribe page a lead reaches from an email's link (no sign-in).
import { expect, test } from "@playwright/test"
import { api, MANAGER, connectedMailbox, harness, resetHarness } from "./helpers"

let link = ""

test.beforeAll(async () => {
  const workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  const c = await api(MANAGER, workspaceId)
  const campaign = (await c.post("/campaigns", {
    name: "E2E unsubscribe", channel: "email",
    schedule: { timezone: "UTC", start: "00:00", end: "23:59", days: [1, 2, 3, 4, 5, 6, 7] },
    steps: [{ delayDays: 0, action: "email", threadMode: "new", subject: "{{email1Subject}}", body: "{{email1Body}}" }],
    rules: { unsubscribeLink: "all", unsubscribeText: "Unsubscribe" },
  })) as { id: string }
  const leads = (await c.get(`/campaigns/${campaign.id}/candidates?q=lead1`)) as { id: string; email: string }[]
  await c.post(`/campaigns/${campaign.id}/enrollments`, { leadIds: [leads.find((l) => l.email === "lead1@leads.test")!.id] })
  await c.patch(`/campaigns/${campaign.id}/status`, { status: "active" })
  expect(harness("tick", "send", "--due").sent).toBe(1)
  // The link, from the email as delivered (read through the harness's mail helper).
  const found = harness("mail-link", "lead1@leads.test") as { url: string }
  link = found.url
  expect(link).toMatch(/^http:\/\/localhost:3100\/unsubscribe\//)
})

test("the lead confirms on the page and is unsubscribed", async ({ page }) => {
  await page.goto(link)
  await expect(page.getByRole("heading", { name: "Unsubscribe from these emails?" })).toBeVisible()
  await page.getByRole("button", { name: "Unsubscribe" }).click()
  await expect(page.getByRole("heading", { name: "You're unsubscribed" })).toBeVisible()
})

test("an altered link says it isn't valid, and names nobody", async ({ page }) => {
  await page.goto(link.slice(0, -1) + (link.endsWith("A") ? "B" : "A"))
  await page.getByRole("button", { name: "Unsubscribe" }).click()
  await expect(page.getByRole("heading", { name: "This link isn't valid" })).toBeVisible()
  await expect(page.getByText("lead1@leads.test")).toHaveCount(0)
})
