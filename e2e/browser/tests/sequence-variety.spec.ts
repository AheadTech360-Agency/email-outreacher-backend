// specs/004-sequence-variants: spintax, A/B variants and subsequences in the campaign editor. Blocks run in order.
import { expect, test } from "@playwright/test"
import { MANAGER, SALES, api, connectedMailbox, harness, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

let subsequenceCampaign = ""

test.beforeAll(async () => {
  resetHarness()
})

test.describe("spintax", () => {
  test("the editor counts versions, shows a sample, and refuses a broken group", async ({ page }) => {
    await signIn(page, MANAGER)
    await page.goto("/config/campaigns/new")
    await page.getByLabel("Campaign name").fill("E2E spintax")
    const text = page.getByLabel("Text of email 1")
    await text.fill("{Hi|Hello|Hey} there, {quick idea|one thought} for you.")
    await expect(page.getByText("6 versions")).toBeVisible()
    await expect(page.getByText(/^Sample: (Hi|Hello|Hey) there, (quick idea|one thought) for you\.$/)).toBeVisible()

    await text.fill("{Hi|Hello there, one thought for you.")
    await expect(page.getByText(/never closed/).first()).toBeVisible()
    await page.getByRole("button", { name: "Create campaign" }).click()
    await expect(page.getByText(/Email 1.*never closed/).first()).toBeVisible()
    await expect(page).toHaveURL(/\/config\/campaigns\/new/)
  })
})

test.describe("variants", () => {
  test("add variant B, split it, and pause it while the campaign runs", async ({ page }) => {
    const workspaceId = resetHarness()
    await connectedMailbox(workspaceId)
    await signIn(page, MANAGER)
    await page.goto("/config/campaigns/new")
    await page.getByLabel("Campaign name").fill("E2E variants")
    await page.getByLabel("Text of email 1").fill("Variant A text for you.")
    await page.getByRole("button", { name: "Add variant to email 1" }).click()
    await page.getByLabel("Text of email 1, variant B").fill("Variant B text for you.")
    await expect(page.getByText("2 variants · A 50% · B 50%")).toBeVisible()
    await page.getByRole("radio", { name: "Percent" }).click()
    await page.getByLabel("Share of variant A (%)").fill("70")
    await page.getByLabel("Share of variant B (%)").fill("30")
    await expect(page.getByText("2 variants · A 70% · B 30%")).toBeVisible()
    await page.getByRole("button", { name: "Create campaign" }).click()
    await expect(page.getByRole("button", { name: "Start" })).toBeVisible()
    await page.getByRole("button", { name: "Start" }).click()
    await expect(page.getByText(/Running/).first()).toBeVisible()
    await page.getByRole("tab", { name: "Emails" }).click()
    await page.getByRole("button", { name: "Pause variant B" }).click()
    await expect(page.getByText("2 variants · A 70% · B 30% (paused)")).toBeVisible()
    await expect(page.getByLabel("Text of email 1, variant B")).toBeDisabled()
  })
})

test.describe("subsequences", () => {
  test("add a subsequence, and it emails the lead the AI tags Interested", async ({ page }) => {
    const workspaceId = resetHarness()
    await connectedMailbox(workspaceId)
    const c = await api(MANAGER, workspaceId)
    const campaign = (await c.post("/campaigns", {
      name: "E2E subsequences", channel: "email",
      schedule: { timezone: "UTC", start: "00:00", end: "23:59", days: [1, 2, 3, 4, 5, 6, 7] },
      steps: [{ delayDays: 0, action: "email", threadMode: "new", subject: "{{email1Subject}}", body: "{{email1Body}}" }],
    })) as { id: string }
    subsequenceCampaign = campaign.id
    await signIn(page, MANAGER)
    await page.goto(`/config/campaigns/${campaign.id}`)
    await page.getByRole("tab", { name: "Subsequences" }).click()
    await page.getByRole("button", { name: "Add subsequence" }).click()
    const dialog = page.getByRole("dialog", { name: "Add subsequence" })
    await dialog.getByLabel("Name").fill("Booking link")
    await dialog.getByLabel("Starts when").click()
    await page.getByRole("option", { name: "The tag becomes…" }).click()
    await dialog.getByLabel("Tag", { exact: true }).click()
    await page.getByRole("option", { name: "Interested", exact: true }).click()
    await dialog.getByLabel("Also when the AI sets this tag").check()
    await dialog.getByLabel("Text of subsequence email 1").fill("Here is my calendar: cal.test/ava")
    await dialog.getByRole("button", { name: "Save subsequence" }).click()
    await expect(page.getByText("Booking link")).toBeVisible()
    await expect(page.getByText("When the tag becomes Interested (a person's or the AI's)")).toBeVisible()

    const leads = (await c.get(`/campaigns/${campaign.id}/candidates?q=lead1`)) as { id: string; email: string }[]
    await c.post(`/campaigns/${campaign.id}/enrollments`, { leadIds: [leads.find((l) => l.email === "lead1@leads.test")!.id] })
    await c.patch(`/campaigns/${campaign.id}/status`, { status: "active" })
    expect(harness("tick", "send", "--due").sent).toBe(1)
    harness("lead-says", "lead1", "interested")
    expect(harness("tick", "send", "--advance", "16m").subsequences_sent).toBe(1)

    await page.goto("/config/inbox")
    await page.getByRole("tab", { name: "Non-warmup" }).click()
    await page.getByRole("list", { name: "Conversations" }).getByRole("listitem").filter({ hasText: "Mia Lopez" }).getByRole("button").click()
    const last = page.getByRole("region", { name: "Conversation" }).getByRole("article").last()
    await expect(last).toContainText("Booking link")
    await expect(last).toContainText("cal.test/ava")
  })
})

test.describe("overview", () => {
  test("Sales see variants and subsequences without edit controls", async ({ page }) => {
    await signIn(page, SALES)
    await page.goto(`/config/campaigns/${subsequenceCampaign}`)
    await page.getByRole("tab", { name: "Subsequences" }).click()
    await expect(page.getByText("Booking link")).toBeVisible()
    await expect(page.getByText("1 started")).toBeVisible()
    await expect(page.getByRole("button", { name: "Add subsequence" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: /Pause Booking link/ })).toHaveCount(0)
  })
})
