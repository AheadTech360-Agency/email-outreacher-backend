// specs/006-mailbox-panel: a mailbox's side panel, the capacity summary and the warm-up status.
// Blocks run in order and build on each other.
import { expect, test, type Page } from "@playwright/test"
import { MANAGER, SALES, SENDER, api, connectedMailbox, harness, harnessEnv, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

const ALL_DAY = { timezone: "UTC", start: "00:00", end: "23:59", days: [1, 2, 3, 4, 5, 6, 7] }
const FIRST = { delayDays: 0, action: "email", threadMode: "new", subject: "{{email1Subject}}", body: "{{email1Body}}" }

let workspaceId = ""
let campaignId = ""

/** Send passes until `want` emails went: jump to the next due send, then past the mailbox gap, in turn. */
function sendAll(want: number) {
  let sent = 0
  for (let i = 0; i < 12 && sent < want; i++) sent += Number(harness("tick", "send", ...(i % 2 === 0 ? ["--due"] : ["--advance", "16m"])).sent)
  expect(sent).toBe(want)
}

test.beforeAll(async () => {
  test.setTimeout(240_000)
  workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  const c = await api(MANAGER, workspaceId)
  const made = (await c.post("/campaigns", { name: "E2E panel", channel: "email", schedule: ALL_DAY, steps: [FIRST] })) as { id: string }
  campaignId = made.id
  const found = (await c.get(`/campaigns/${made.id}/candidates?q=leads.test`)) as { id: string; email: string }[]
  await c.post(`/campaigns/${made.id}/enrollments`, { leadIds: ["lead1@leads.test", "lead2@leads.test"].map((e) => found.find((l) => l.email === e)!.id) })
  await c.patch(`/campaigns/${made.id}/status`, { status: "active" })
  sendAll(2)
  harness("align-days")
})

async function openSenders(page: Page, who: string) {
  await signIn(page, who)
  await page.goto("/config/senders")
  await expect(page.getByRole("heading", { name: "Sending accounts" })).toBeVisible()
}

function panel(page: Page, address = SENDER) {
  return page.getByRole("dialog", { name: address })
}

const ACTIONS = ["Edit", "Edit tags", "Test connection", "Pause", "Move to warming", "Delete"]

test.describe("overview", () => {
  test("a click opens the mailbox's panel with its capacity, activity, chart, outcomes and campaigns", async ({ page }) => {
    await openSenders(page, MANAGER)
    await page.getByRole("button", { name: `Open ${SENDER}` }).click()
    const p = panel(page)
    await expect(p).toBeVisible()
    await expect(p.getByText("Connected", { exact: true })).toBeVisible()
    await expect(p.getByText("Sending pool", { exact: true })).toBeVisible()
    await expect(p.getByText("2 of 30 sent today")).toBeVisible()
    await expect(p.getByText("28 left")).toBeVisible()
    await expect(p.getByText("Resets at 00:00 UTC")).toBeVisible()
    await expect(p.getByRole("group", { name: "Today", exact: true })).toContainText("2")
    await expect(p.getByRole("group", { name: "Last 30 days", exact: true })).toContainText("2")
    await p.getByRole("button", { name: "Show table" }).click()
    const days = p.getByRole("table", { name: "Sent per day, 30 days (table)" }).getByRole("row")
    await expect(days).toHaveCount(31) // the header and 30 days
    const outcomes = p.getByRole("table", { name: "Campaign outcomes, 30 days" })
    await expect(outcomes.getByRole("row", { name: /^Sent/ })).toContainText("2")
    await expect(outcomes.getByRole("row", { name: /^Contacted/ })).toContainText("2")
    await expect(outcomes.getByRole("row", { name: /^Replied/ })).toContainText("0%")
    await expect(p.getByRole("link", { name: "E2E panel" })).toHaveAttribute("href", `/config/campaigns/${campaignId}`)
    for (const name of ACTIONS) await expect(p.getByRole("button", { name, exact: true })).toBeVisible()
  })

  test("the panel opens from the keyboard, and Escape returns to the row", async ({ page }) => {
    await openSenders(page, MANAGER)
    const row = page.getByRole("button", { name: `Open ${SENDER}` })
    await row.focus()
    await page.keyboard.press("Enter")
    await expect(panel(page)).toBeVisible()
    await page.keyboard.press("Escape")
    await expect(panel(page)).toBeHidden()
    await expect(row).toBeFocused()
  })

  test("Sales sees the same panel without edit, pause, move, test or delete", async ({ page }) => {
    await openSenders(page, SALES)
    await page.getByRole("button", { name: `Open ${SENDER}` }).click()
    const p = panel(page)
    await expect(p.getByText("2 of 30 sent today")).toBeVisible()
    for (const name of ACTIONS) await expect(p.getByRole("button", { name, exact: true })).toHaveCount(0)
  })
})

test.describe("failures", () => {
  const GATED = "send2@coldbrew.test"
  const BROKEN = "spare1@coldbrew.test"

  test.beforeAll(async () => {
    test.setTimeout(240_000)
    const env = harnessEnv()
    const c = await api(MANAGER, workspaceId)
    const box = (pw: string, address: string, port: number) => ({
      fromEmail: address, provider: "custom", smtpHost: "127.0.0.1", smtpPort: port, smtpSecurity: "ssl", smtpUsername: address,
      smtpPassword: pw, imapHost: "127.0.0.1", imapPort: 3993, imapSecurity: "ssl", imapUsername: address, imapPassword: pw, pool: "sending",
    })
    // spare1 is added with a wrong password: its connection check fails. (Before the ticks: no API call after them,
    // so a kept-alive connection the API closed meanwhile isn't reused.)
    const broken = (await c.post("/senders", box("not-the-password", BROKEN, 3465))) as { id: string }
    await c.post(`/senders/${broken.id}/test`)
    // send2 goes through the SMTP gate, which refuses slow@later.test for now: each attempt fails, retried an hour later.
    const gated = (await c.post("/senders", box(env.HARNESS_MAILBOX_PASSWORD, GATED, 3466))) as { id: string }
    expect(((await c.post(`/senders/${gated.id}/test`)) as { ok: boolean }).ok).toBe(true)
    const made = (await c.post("/campaigns", {
      name: "E2E failing", channel: "email", schedule: ALL_DAY, steps: [FIRST], mailboxes: { tags: [], senderIds: [gated.id] },
    })) as { id: string }
    const found = (await c.get(`/campaigns/${made.id}/candidates?q=later.test`)) as { id: string; email: string }[]
    await c.post(`/campaigns/${made.id}/enrollments`, { leadIds: [found.find((l) => l.email === "slow@later.test")!.id] })
    await c.patch(`/campaigns/${made.id}/status`, { status: "active" })
    let failed = 0
    for (let i = 0; i < 8 && failed < 3; i++) failed += Number(harness("tick", "send", "--due").failed)
    expect(failed).toBe(3) // the engine stops a lead after its third failed attempt
    harness("align-days")
  })

  test("the panel shows the failed attempts and the latest error in full", async ({ page }) => {
    await openSenders(page, MANAGER)
    await page.getByRole("button", { name: `Open ${GATED}` }).click()
    const p = panel(page, GATED)
    await expect(p.getByText("3 failed send attempts", { exact: false })).toBeVisible()
    await expect(p.getByLabel("Latest error")).toContainText("451")
    await expect(p.getByRole("list", { name: "Recent failed sends" }).getByRole("listitem")).toHaveCount(3)
    await expect(p.getByRole("list", { name: "Recent failed sends" }).getByRole("listitem").first()).toContainText("E2E failing")
  })

  test("a mailbox that can't connect shows why at the top", async ({ page }) => {
    await openSenders(page, MANAGER)
    await page.getByRole("button", { name: `Open ${BROKEN}` }).click()
    const p = panel(page, BROKEN)
    await expect(p.getByText("Can't connect", { exact: true })).toBeVisible()
    await expect(p.getByRole("alert")).toContainText("refused the username or password")
  })
})

test.describe("capacity", () => {
  test.beforeAll(async () => {
    // send1 sent 2 today; a daily limit of 2 makes it full. (send2 is connected with nothing counted; spare1 can't connect.)
    const c = await api(MANAGER, workspaceId)
    const boxes = (await c.get("/senders")) as Record<string, unknown>[]
    const s = boxes.find((b) => b.fromEmail === SENDER)!
    const keep = ["label", "fromName", "fromEmail", "provider", "personaId", "smtpHost", "smtpPort", "smtpSecurity", "smtpUsername",
      "imapHost", "imapPort", "imapSecurity", "imapUsername", "pool", "warmupDailyTarget", "warmupReplyPercent"]
    await c.put(`/senders/${s.id}`, { ...Object.fromEntries(keep.map((k) => [k, s[k]])), dailyLimit: 2 })
    expect(((await c.post(`/senders/${s.id}/test`)) as { ok: boolean }).ok).toBe(true)
  })

  test("the summary shows connected mailboxes, today's sends against the limits and the room left; a full mailbox says so", async ({ page }) => {
    await openSenders(page, MANAGER)
    const summary = page.getByRole("region", { name: "Sending capacity today" })
    await expect(summary.getByRole("group", { name: "Connected mailboxes" })).toContainText("2 of 3")
    await expect(summary.getByRole("group", { name: "Sent today" })).toContainText("2")
    await expect(summary.getByRole("group", { name: "Sent today" })).toContainText("of 32")
    await expect(summary.getByRole("group", { name: "Left today" })).toContainText("30")
    await expect(summary).toContainText("Resets at 00:00 UTC")
    await expect(page.getByRole("listitem").filter({ hasText: SENDER })).toContainText("Full")
    await expect(page.getByRole("listitem").filter({ hasText: "send2@coldbrew.test" })).not.toContainText("Full")
  })
})

test.describe("warm-up", () => {
  const WARM1 = "warm1@coldbrew.test"

  test.beforeAll(async () => {
    const env = harnessEnv()
    const c = await api(MANAGER, workspaceId)
    for (const address of [WARM1, "warm2@coldbrew.test"]) {
      const pw = env.HARNESS_MAILBOX_PASSWORD
      const made = (await c.post("/senders", {
        fromEmail: address, provider: "custom", smtpHost: "127.0.0.1", smtpPort: 3465, smtpSecurity: "ssl", smtpUsername: address, smtpPassword: pw,
        imapHost: "127.0.0.1", imapPort: 3993, imapSecurity: "ssl", imapUsername: address, imapPassword: pw, pool: "warming", warmupDailyTarget: 20,
      })) as { id: string }
      expect(((await c.post(`/senders/${made.id}/test`)) as { ok: boolean }).ok).toBe(true)
    }
  })

  test("a warming mailbox's panel opens on Warm-up, with today's target and its status; the row shows the same status", async ({ page }) => {
    await signIn(page, MANAGER)
    await page.goto("/config/warming")
    await expect(page.getByRole("listitem").filter({ hasText: WARM1 })).toContainText("Too early")
    await page.getByRole("button", { name: `Open ${WARM1}` }).click()
    const p = panel(page, WARM1)
    await expect(p.getByRole("tab", { name: "Warm-up" })).toHaveAttribute("aria-selected", "true")
    await expect(p.getByText("0 of 20 today")).toBeVisible() // its full target from day one (no ramp)
    await expect(p.getByText("working up to")).toHaveCount(0)
    await expect(p.getByText("left at the current ramp")).toHaveCount(0)
    await expect(p.getByRole("status", { name: "Warm-up status" })).toContainText("Too early")
    await expect(p.getByRole("button", { name: "Move to sending", exact: true })).toBeVisible()
  })

  test("a sending mailbox's panel has no Warm-up tab", async ({ page }) => {
    await openSenders(page, MANAGER)
    await page.getByRole("button", { name: `Open ${SENDER}` }).click()
    const p = panel(page)
    await expect(p.getByText("2 of 2 sent today")).toBeVisible()
    await expect(p.getByRole("tab", { name: "Warm-up" })).toHaveCount(0)
  })
})
