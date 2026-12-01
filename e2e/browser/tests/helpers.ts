// Shared steps for the browser suite: the harness's settings, signing in, the harness command line, and the API.
import { execFileSync } from "node:child_process"
import { readFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { expect, type Page } from "@playwright/test"

const here = path.dirname(fileURLToPath(import.meta.url))
export const E2E_DIR = path.resolve(here, "..", "..")

export const MANAGER = "manager@coldbrew.test"
export const SALES = "sales@coldbrew.test"
export const SENDER = "send1@coldbrew.test"
export const MAIL_HOST = "127.0.0.1"

/** The harness settings (e2e/.state/harness.env): passwords and keys are random per `up`. */
export function harnessEnv(): Record<string, string> {
  const text = readFileSync(path.join(E2E_DIR, ".state", "harness.env"), "utf8")
  return Object.fromEntries(
    text
      .split(/\r?\n/)
      .filter((l) => l && !l.startsWith("#") && l.includes("="))
      .map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]),
  )
}

/** Run e2e\harness.cmd <args> and return the JSON its last line prints (tick, seed, reset). */
export function harness(...args: string[]): Record<string, unknown> {
  const out = execFileSync("cmd.exe", ["/d", "/c", path.join(E2E_DIR, "harness.cmd"), ...args], { encoding: "utf8", timeout: 120_000 })
  const last = out.trim().split(/\r?\n/).pop() ?? "{}"
  return JSON.parse(last)
}

export async function signIn(page: Page, email: string): Promise<void> {
  await page.goto("/config/login")
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(harnessEnv().HARNESS_ACCOUNT_PASSWORD)
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible()
}

/** The API as a signed-in person, for setup a test isn't about (the same calls the dashboard makes). */
export async function api(email: string, workspaceId: string) {
  const env = harnessEnv()
  const auth = await fetch(`${env.SUPABASE_URL}/auth/v1/token?grant_type=password`, {
    method: "POST",
    headers: { apikey: env.HARNESS_SUPABASE_PUBLISHABLE_KEY, "content-type": "application/json" },
    body: JSON.stringify({ email, password: env.HARNESS_ACCOUNT_PASSWORD }),
  })
  const token = ((await auth.json()) as { access_token: string }).access_token
  const headers = { "X-Coldbrew-Secret": env.API_SECRET, Authorization: `Bearer ${token}`, "X-Workspace-Id": workspaceId, "content-type": "application/json" }
  const call = async (method: string, url: string, body?: unknown) => {
    const res = await fetch(`http://127.0.0.1:8100/api/v1${url}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
    if (!res.ok) throw new Error(`${method} ${url} -> ${res.status}: ${await res.text()}`)
    return res.status === 204 ? null : res.json()
  }
  return {
    get: (u: string) => call("GET", u),
    post: (u: string, b?: unknown) => call("POST", u, b),
    patch: (u: string, b: unknown) => call("PATCH", u, b),
    put: (u: string, b: unknown) => call("PUT", u, b),
  }
}

/** A connected sending mailbox, added through the API (for tests that aren't about adding one). */
export async function connectedMailbox(workspaceId: string, address = SENDER): Promise<void> {
  const env = harnessEnv()
  const c = await api(MANAGER, workspaceId)
  const sender = (await c.post("/senders", {
    fromEmail: address, provider: "custom", smtpHost: MAIL_HOST, smtpPort: 3465, smtpSecurity: "ssl", smtpUsername: address,
    smtpPassword: env.HARNESS_MAILBOX_PASSWORD, imapHost: MAIL_HOST, imapPort: 3993, imapSecurity: "ssl", imapUsername: address,
    imapPassword: env.HARNESS_MAILBOX_PASSWORD, pool: "sending",
  })) as { id: string }
  const tested = (await c.post(`/senders/${sender.id}/test`)) as { ok: boolean }
  expect(tested.ok).toBe(true)
}

/** Clean data and the seed; returns the seed workspace's id. */
export function resetHarness(): string {
  return String(harness("reset").workspace_id)
}
