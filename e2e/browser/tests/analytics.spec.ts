// specs/005-sending-analytics: the Analytics page, a campaign's Analytics tab, the Tags view and the campaign list.
// Blocks run in order and build on each other.
import { expect, test, type Page } from "@playwright/test"
import { MANAGER, api, connectedMailbox, harness, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

const ALL_DAY = { timezone: "UTC", start: "00:00", end: "23:59", days: [1, 2, 3, 4, 5, 6, 7] }
const FIRST = { delayDays: 0, action: "email", threadMode: "new", subject: "{{email1Subject}}", body: "{{email1Body}}" }
const FOLLOW_UP = { delayDays: 2, action: "email", threadMode: "reply", subject: "", body: "{{followUp}}" }

let workspaceId = ""
const campaignIds: Record<string, string> = {}

async function campaign(name: string, steps: object[], leads: string[]) {
  const c = await api(MANAGER, workspaceId)
  const made = (await c.post("/campaigns", { name, channel: "email", schedule: ALL_DAY, steps })) as { id: string }
  const found = (await c.get(`/campaigns/${made.id}/candidates?q=leads.test`)) as { id: string; email: string }[]
  await c.post(`/campaigns/${made.id}/enrollments`, { leadIds: leads.map((e) => found.find((l) => l.email === e)!.id) })
  await c.patch(`/campaigns/${made.id}/status`, { status: "active" })
  campaignIds[name] = made.id
}

/** Send passes until `want` emails went: jump to the next due send, then past the mailbox gap, in turn. */
function sendAll(want: number) {
  let sent = 0
  for (let i = 0; i < 12 && sent < want; i++) sent += Number(harness("tick", "send", ...(i % 2 === 0 ? ["--due"] : ["--advance", "16m"])).sent)
  expect(sent).toBe(want)
}

test.beforeAll(async () => {
  workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  await campaign("E2E analytics A", [FIRST, FOLLOW_UP], ["lead1@leads.test", "lead2@leads.test"])
  await campaign("E2E analytics B", [FIRST], ["lead3@leads.test"])
})

function tile(page: Page, name: string) {
  return page.getByRole("group", { name, exact: true })
}

async function openAnalytics(page: Page) {
  await signIn(page, MANAGER)
  await page.getByRole("link", { name: "Analytics" }).click()
  await expect(page.getByRole("heading", { name: "Analytics" })).toBeVisible()
}

test.describe("analytics dashboard", () => {
  test("before anything is sent, shares show –", async ({ page }) => {
    await openAnalytics(page)
    await expect(tile(page, "Sent")).toContainText("0")
    await expect(tile(page, "Replies")).toContainText("–")
    await expect(tile(page, "Bounced")).toContainText("–")
  })

  test("the tiles, the replies chart and the campaigns table show the numbers", async ({ page }) => {
    test.setTimeout(240_000) // the send passes and the read run through the harness first
    sendAll(3)
    harness("lead-says", "lead1", "interested")
    harness("align-days")
    await openAnalytics(page)
    await expect(tile(page, "Contacted")).toContainText("3")
    await expect(tile(page, "Sent")).toContainText("3")
    await expect(tile(page, "Replies")).toContainText("1")
    await expect(tile(page, "Replies")).toContainText("33%")
    await expect(tile(page, "Interested")).toContainText("100%")
    await expect(tile(page, "Bounced")).toContainText("0%")

    const days = page.getByRole("table", { name: "Replies per day (table)" }).getByRole("row")
    await expect(days).toHaveCount(8) // a heading row and one per day
    await expect(days.last()).toContainText(/1\s*1$/) // today: one reply, one of them interested

    const rows = page.getByRole("table", { name: "Campaigns" }).getByRole("row")
    await expect(rows.filter({ hasText: "E2E analytics A" })).toContainText("50%") // lead1 stopped by the reply, lead2 has email 2 to come
    await expect(rows.filter({ hasText: "E2E analytics B" })).toContainText("100%")

    await page.getByRole("tab", { name: "14 days" }).click()
    await expect(page.getByRole("table", { name: "Replies per day (table)" }).getByRole("row")).toHaveCount(15)
    await page.getByRole("button", { name: "Show table" }).click()
    await expect(page.getByRole("table", { name: "Replies per day (table)" })).toBeVisible()
  })
})

test.describe("campaign analytics", () => {
  test("the campaign's Analytics tab shows its tiles, chart, breakdown, hours, steps and mailboxes", async ({ page }) => {
    await openAnalytics(page)
    await page.getByRole("table", { name: "Campaigns" }).getByRole("link", { name: "E2E analytics A" }).click()
    await expect(page.getByRole("tab", { name: "Analytics" })).toHaveAttribute("aria-selected", "true")
    await page.getByRole("tab", { name: "All time" }).click()
    await expect(tile(page, "Enrolled")).toContainText("2")
    await expect(tile(page, "Sent")).toContainText("2")
    await expect(tile(page, "Replied")).toContainText("50%")
    await expect(tile(page, "Interested")).toContainText("100%")
    await expect(tile(page, "Queued")).toContainText("1") // lead2: email 2 still to come
    await expect(page.getByRole("table", { name: "Daily outcomes (table)" })).toBeAttached()
    await expect(page.getByText("Out of office isn't counted as a reply")).toBeVisible()
    await expect(page.getByRole("figure", { name: "Sends by hour (UTC)" })).toBeVisible()
    const hours = page.getByRole("table", { name: "Sends by hour (UTC) (table)" }).getByRole("row")
    await expect(hours).toHaveCount(25)
    const steps = page.getByRole("table", { name: "By step" }).getByRole("row")
    await expect(steps.filter({ hasText: "Email 1" })).toContainText(/2\s*2\s*0\s*1\s*50%/)
    await expect(steps.filter({ hasText: "Email 2" })).toContainText(/0\s*0\s*0\s*0\s*–/)
    const boxes = page.getByRole("table", { name: "By mailbox" }).getByRole("row")
    await expect(boxes.filter({ hasText: "send1@coldbrew.test" })).toContainText(/custom\s*2\s*0\s*0%\s*1/)
  })
})

test.describe("variant comparison", () => {
  test("a campaign's Analytics tab compares variants and shows its subsequences", async ({ page }) => {
    test.setTimeout(300_000)
    const c = await api(MANAGER, workspaceId)
    const variants = [
      { letter: "A", subject: "A: idea for {{company}}", body: "Variant A for {{firstName}}.", weight: 1, paused: false },
      { letter: "B", subject: "B: question for {{company}}", body: "Variant B for {{firstName}}.", weight: 1, paused: false },
    ]
    const made = (await c.post("/campaigns", {
      name: "E2E analytics variants", channel: "email", schedule: ALL_DAY,
      steps: [{ delayDays: 0, action: "email", threadMode: "new", subject: variants[0].subject, body: variants[0].body, split: "equal", variants }],
    })) as { id: string }
    await c.post(`/campaigns/${made.id}/subsequences`, {
      name: "Booking", trigger: "tag", tag: "interested", aiTags: true, steps: [{ delayDays: 0, body: "Here is my calendar." }],
    })
    const found = (await c.get(`/campaigns/${made.id}/candidates?q=leads.test`)) as { id: string; email: string }[]
    const leads = ["lead4@leads.test", "lead5@leads.test", "lead6@leads.test", "lead7@leads.test"]
    await c.post(`/campaigns/${made.id}/enrollments`, { leadIds: leads.map((e) => found.find((l) => l.email === e)!.id) })
    await c.patch(`/campaigns/${made.id}/status`, { status: "active" })
    sendAll(4)
    harness("lead-says", "lead4", "interested") // the stand-in AI tags it Interested, which starts Booking
    // The follow-up waits for its mailbox's gap after the last send, so tick until it goes (or give up after 8).
    let followUps = 0
    for (let i = 0; i < 8 && followUps < 1; i++) followUps += Number(harness("tick", "send", "--advance", "16m").subsequences_sent)
    expect(followUps).toBe(1)
    harness("align-days")

    await signIn(page, MANAGER)
    await page.goto(`/config/campaigns/${made.id}?tab=analytics`)
    await page.getByRole("tab", { name: "All time" }).click()
    const compare = page.getByRole("table", { name: "Email 1: A vs B" }).getByRole("row")
    await expect(compare.filter({ hasText: /^A/ })).toContainText(/2\s*2/)
    await expect(compare.filter({ hasText: /^B/ })).toContainText(/2\s*2/)
    await expect(compare.filter({ hasText: "Best reply rate" })).toContainText("50%") // lead4's variant
    await expect(compare.filter({ hasText: "50%" })).toHaveCount(1)
    const subs = page.getByRole("table", { name: "Subsequences" }).getByRole("row").filter({ hasText: "Booking" })
    await expect(subs).toContainText(/Booking\s*1\s*0\s*1/) // started 1, in progress 0, finished 1 (one email)
  })
})

test.describe("tags view", () => {
  test("the Tags tab counts conversations by tag, and a count opens the Master Inbox filtered to it", async ({ page }) => {
    await openAnalytics(page)
    await page.getByRole("tab", { name: "Tags" }).click()
    await page.getByRole("tab", { name: "30 days" }).click()
    const overall = page.getByRole("table", { name: "All campaigns" }).getByRole("row")
    await expect(overall.filter({ hasText: "Interested" }).first()).toContainText(/Interested\s*0\s*2\s*2/) // lead1 and lead4, by the AI
    await expect(overall.filter({ hasText: "Unsubscribe" })).toContainText(/0\s*0\s*0/)
    await page.getByRole("link", { name: "Interested in E2E analytics A: 1" }).click()
    await expect(page.getByRole("heading", { name: "Master Inbox" })).toBeVisible()
    await expect(page.getByLabel("Tag", { exact: true })).toContainText("Interested")
    await expect(page.getByLabel("Campaign", { exact: true })).toContainText("E2E analytics A")
    const rows = page.getByRole("list", { name: "Conversations" }).getByRole("listitem")
    await expect(rows).toHaveCount(1)
    await expect(rows.first()).toContainText("Mia Lopez")
  })
})

test.describe("campaign list columns", () => {
  test("the campaign list shows status, steps, mailboxes, limit, sends, replies, bounce rate, completion and who made it", async ({ page }) => {
    await signIn(page, MANAGER)
    await page.goto("/config/campaigns")
    const table = page.getByRole("table", { name: "Campaigns" })
    for (const heading of ["Status", "Steps", "Mailboxes", "Daily limit", "Sends", "Replies", "Bounce rate", "Complete", "Created by"]) {
      await expect(table.getByRole("columnheader", { name: heading, exact: true })).toBeVisible()
    }
    const a = table.getByRole("row").filter({ hasText: "E2E analytics A" })
    // Running, 2 steps, 1 mailbox, no limit of its own, 2 sent, 1 reply, 0% bounced, 1 of 2 finished, made by the manager.
    await expect(a).toContainText(/Running.*2\s*1\s*None\s*2\s*1\s*0%\s*50%\s*E2E Manager/)
  })
})
