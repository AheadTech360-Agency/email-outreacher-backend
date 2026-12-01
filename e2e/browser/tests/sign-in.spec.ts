// US5 scenario 1: a Management account signs in to the sending dashboard.
import { expect, test } from "@playwright/test"
import { MANAGER, resetHarness, signIn } from "./helpers"

test.beforeAll(() => {
  resetHarness()
})

test("a Management account signs in and lands on the overview", async ({ page }) => {
  await signIn(page, MANAGER)
  await expect(page).toHaveURL(/\/config\/?$/)
  await expect(page.getByText("Add your first mailbox")).toBeVisible()
})
