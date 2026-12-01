// specs/003-master-inbox: the Master Inbox on the sending dashboard. One campaign, two leads: lead1 (Mia Lopez)
// replies, lead2 (Noah Patel) is out of the office. Blocks run in order and build on each other.
import { expect, test, type Page } from "@playwright/test"
import { MANAGER, SALES, api, connectedMailbox, harness, resetHarness, signIn } from "./helpers"

test.describe.configure({ mode: "serial" })

let workspaceId = ""

test.beforeAll(async () => {
  workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  const c = await api(MANAGER, workspaceId)
  const campaign = (await c.post("/campaigns", {
    name: "E2E inbox", channel: "email",
    schedule: { timezone: "UTC", start: "00:00", end: "23:59", days: [1, 2, 3, 4, 5, 6, 7] },
    steps: [{ delayDays: 0, action: "email", threadMode: "new", subject: "{{email1Subject}}", body: "{{email1Body}}" }],
  })) as { id: string }
  const leads = (await c.get(`/campaigns/${campaign.id}/candidates?q=leads.test`)) as { id: string; email: string }[]
  const ids = ["lead1@leads.test", "lead2@leads.test"].map((e) => leads.find((l) => l.email === e)!.id)
  await c.post(`/campaigns/${campaign.id}/enrollments`, { leadIds: ids })
  await c.patch(`/campaigns/${campaign.id}/status`, { status: "active" })
  let sent = 0
  // Each lead's send time is spread across the window, so the second may be due hours after the first, or already due
  // and waiting out the mailbox gap (5-15 min): jump to the next due send, then past the gap, in turn.
  for (let i = 0; i < 8 && sent < 2; i++) sent += Number(harness("tick", "send", ...(i % 2 === 0 ? ["--due"] : ["--advance", "16m"])).sent)
  expect(sent).toBe(2)
  harness("lead-says", "lead1", "reply")
  harness("lead-says", "lead2", "out_of_office")
})

function conversations(page: Page) {
  return page.getByRole("list", { name: "Conversations" }).getByRole("listitem")
}

async function openInbox(page: Page, who = SALES) {
  await signIn(page, who)
  await page.getByRole("link", { name: /Master Inbox/ }).click()
  await expect(page.getByRole("heading", { name: "Master Inbox" })).toBeVisible()
}

test.describe("inbox list", () => {
  test("Smart shows the reply; the other views, search and the empty state", async ({ page }) => {
    await openInbox(page)
    await expect(page.getByRole("link", { name: /Master Inbox/ })).toContainText("1")
    await expect(conversations(page)).toHaveCount(1)
    const mia = conversations(page).first()
    await expect(mia).toContainText("Mia Lopez")
    await expect(mia).toContainText("Unread")
    await expect(mia).toContainText("Re: Quick idea for Glow Med Spa")
    await expect(mia).toContainText("Thanks, this sounds interesting.")
    await expect(mia).toContainText("Neutral")

    await page.getByRole("tab", { name: "Non-warmup" }).click()
    await expect(conversations(page)).toHaveCount(2)
    await expect(conversations(page).filter({ hasText: "Noah Patel" })).toContainText("Out of office")

    await page.getByRole("tab", { name: "All" }).click()
    await expect(page.getByRole("heading", { name: "Warm-up" })).toBeVisible()

    await page.getByRole("tab", { name: "Non-warmup" }).click()
    await page.getByLabel("Search conversations").fill("Patel")
    await expect(conversations(page)).toHaveCount(1)
    await expect(conversations(page).first()).toContainText("Noah Patel")
    await page.getByLabel("Search conversations").fill("nothing like this")
    await expect(page.getByText("No conversations match these filters.")).toBeVisible()
  })
})

test.describe("inbox thread", () => {
  test("opening a row shows the conversation in order and marks it read", async ({ page }) => {
    await openInbox(page)
    await conversations(page).filter({ hasText: "Mia Lopez" }).getByRole("button").click()
    const thread = page.getByRole("region", { name: "Conversation" })
    await expect(thread.getByText("send1@coldbrew.test · E2E inbox")).toBeVisible()
    await expect(thread.getByText("Finished")).toBeVisible() // a one-email campaign: done before the reply came
    const messages = thread.getByRole("article")
    await expect(messages).toHaveCount(2)
    await expect(messages.nth(0)).toContainText("Quick idea for Glow Med Spa")
    await expect(messages.nth(1)).toContainText("Thanks, this sounds interesting. Can we talk Thursday?")
    await expect(messages.nth(1).getByRole("button", { name: "Show quoted text" })).toBeVisible()
    await expect(conversations(page).filter({ hasText: "Mia Lopez" })).not.toContainText("Unread")
  })
})

test.describe("inbox answer", () => {
  async function openMia(page: Page) {
    await openInbox(page)
    await page.getByRole("tab", { name: "Non-warmup" }).click()
    await conversations(page).filter({ hasText: "Mia Lopez" }).getByRole("button").click()
    await expect(page.getByRole("region", { name: "Conversation" })).toBeVisible()
  }

  test("a paused mailbox: the reason shows and the typed answer is kept", async ({ page }) => {
    const c = await api(MANAGER, workspaceId)
    const senders = (await c.get("/senders")) as { id: string; fromEmail: string }[]
    const id = senders.find((s) => s.fromEmail === "send1@coldbrew.test")!.id
    await c.patch(`/senders/${id}/status`, { paused: true })
    try {
      await openMia(page)
      await page.getByLabel("Your answer").fill("Is Thursday good for you?")
      await page.getByRole("button", { name: "Send answer" }).click()
      await expect(page.getByRole("region", { name: "Answer" }).getByRole("alert")).toContainText("can't send right now")
      await page.reload()
      await expect(page.getByLabel("Your answer")).toHaveValue("Is Thursday good for you?")
    } finally {
      await c.patch(`/senders/${id}/status`, { paused: false })
      await c.post(`/senders/${id}/test`) // resuming leaves a mailbox to be tested again before it sends
    }
  })

  test("sending an answer shows it in the thread and takes the conversation out of Smart", async ({ page }) => {
    await openMia(page)
    await page.getByLabel("Your answer").fill("Happy to chat Thursday at 3pm.")
    await page.getByRole("button", { name: "Send answer" }).click()
    const thread = page.getByRole("region", { name: "Conversation" })
    await expect(thread.getByRole("article").last()).toContainText("Happy to chat Thursday at 3pm.")
    await expect(thread.getByRole("article").last()).toContainText("E2E Sales")
    await expect(page.getByLabel("Your answer")).toHaveValue("")
    await page.getByRole("tab", { name: "Smart" }).click()
    await expect(page.getByText("Nothing needs you right now.")).toBeVisible()
  })
})

async function openMiaIn(page: Page, who = SALES) {
  await openInbox(page, who)
  await page.getByRole("tab", { name: "Non-warmup" }).click()
  await conversations(page).filter({ hasText: "Mia Lopez" }).getByRole("button").click()
  await expect(page.getByRole("region", { name: "Conversation" })).toBeVisible()
}

test.describe("inbox tags", () => {
  test("a person changes the tag; the badge and the Tag filter follow", async ({ page }) => {
    await openMiaIn(page)
    const thread = page.getByRole("region", { name: "Conversation" })
    await thread.getByRole("button", { name: /Change tag/ }).click()
    await page.getByRole("menuitemradio", { name: "Interested", exact: true }).click()
    await expect(thread.getByText("Set by E2E Sales")).toBeVisible()
    await expect(thread.getByRole("button", { name: /Change tag \(now Interested\)/ })).toBeVisible()
    await page.getByLabel("Tag", { exact: true }).click()
    await page.getByRole("option", { name: "Interested", exact: true }).click()
    await expect(conversations(page)).toHaveCount(1)
    await expect(conversations(page).first()).toContainText("Mia Lopez")
  })
})

test.describe("inbox housekeeping", () => {
  test("archive, unarchive and mark unread", async ({ page }) => {
    await openMiaIn(page)
    const thread = page.getByRole("region", { name: "Conversation" })
    await thread.getByRole("button", { name: "Archive" }).click()
    await expect(conversations(page).filter({ hasText: "Mia Lopez" })).toHaveCount(0)
    await page.getByLabel("Archived").check()
    await expect(conversations(page).filter({ hasText: "Mia Lopez" })).toHaveCount(1)
    await thread.getByRole("button", { name: "Unarchive" }).click()
    await page.getByLabel("Archived").uncheck()
    await expect(conversations(page).filter({ hasText: "Mia Lopez" })).toHaveCount(1)
    await thread.getByRole("button", { name: "Mark unread" }).click()
    await expect(conversations(page).filter({ hasText: "Mia Lopez" })).toContainText("Unread")
  })

  test("forward a message to a colleague", async ({ page }) => {
    await openMiaIn(page)
    const thread = page.getByRole("region", { name: "Conversation" })
    await thread.getByRole("article").filter({ hasText: "Can we talk Thursday?" }).getByRole("button", { name: "Forward" }).click()
    await page.getByLabel("Forward to").fill("colleague@forward.test")
    await page.getByLabel("Note (optional)").fill("Can you take this one?")
    await page.getByRole("button", { name: "Forward message" }).click()
    await expect(page.getByText("Forwarded to colleague@forward.test").first()).toBeVisible()
    await expect(thread.getByRole("article").filter({ hasText: "Forwarded to colleague@forward.test" })).toContainText("Can you take this one?")
  })

  test("Sales unsubscribes the lead but can't remove them from the blacklist", async ({ page }) => {
    await openMiaIn(page)
    const thread = page.getByRole("region", { name: "Conversation" })
    await expect(thread.getByRole("button", { name: "Remove from blacklist" })).toHaveCount(0)
    await thread.getByRole("button", { name: "Unsubscribe", exact: true }).click()
    await page.getByRole("button", { name: "Unsubscribe Mia Lopez" }).click()
    await expect(thread.getByRole("button", { name: /Change tag \(now Unsubscribe\)/ })).toBeVisible()
    await expect(thread.getByRole("button", { name: "Remove from blacklist" })).toHaveCount(0)
  })

  test("a manager removes the lead from the blacklist", async ({ page }) => {
    await openMiaIn(page, MANAGER)
    const thread = page.getByRole("region", { name: "Conversation" })
    await thread.getByRole("button", { name: "Remove from blacklist" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Remove from blacklist" }).click()
    await expect(page.getByText("lead1@leads.test is off the blacklist")).toBeVisible()
    await expect(thread.getByRole("button", { name: "Remove from blacklist" })).toHaveCount(0)
  })
})
