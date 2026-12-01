// specs/002-sending-rules US6: tag a mailbox on Sending accounts, then choose that tag for a campaign's Email accounts.
import { expect, test } from "@playwright/test"
import { MANAGER, SENDER, connectedMailbox, resetHarness, signIn } from "./helpers"

test.beforeAll(async () => {
  const workspaceId = resetHarness()
  await connectedMailbox(workspaceId)
  await connectedMailbox(workspaceId, "send2@coldbrew.test")
})

test("a tagged mailbox is what a campaign with that tag sends from", async ({ page }) => {
  await signIn(page, MANAGER)
  await page.goto("/config/senders")
  await page.getByRole("button", { name: `Actions for ${SENDER}` }).click()
  await page.getByRole("menuitem", { name: "Edit tags" }).click()
  const tagInput = page.getByRole("textbox", { name: "Tags" })
  await tagInput.fill("batch-a")
  await tagInput.press("Enter")
  await page.getByRole("button", { name: "Save tags" }).click()
  await expect(page.getByText(`Saved tags for ${SENDER}`)).toBeVisible()
  await expect(page.getByText("batch-a", { exact: true }).first()).toBeVisible()

  await page.goto("/config/campaigns/new")
  await page.getByLabel("Campaign name").fill("E2E tagged campaign")
  const inUse = page.getByTestId("mailboxes-in-use")
  await expect(inUse).toContainText("Sends from 2 mailboxes") // nothing chosen yet: every connected mailbox
  await page.getByRole("button", { name: "batch-a" }).click()
  await expect(inUse).toHaveText(`Sends from 1 mailbox: ${SENDER}.`)
  await page.getByRole("button", { name: "Create campaign" }).click()
  await expect(page).toHaveURL(/\/config\/campaigns\/[0-9a-f-]{36}$/)

  await page.reload()
  await expect(page.getByRole("button", { name: "batch-a" })).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByTestId("mailboxes-in-use")).toHaveText(`Sends from 1 mailbox: ${SENDER}.`)
})
