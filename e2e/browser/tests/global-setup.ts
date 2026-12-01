// Fail fast, with what to do, when the harness isn't up.
export default async function globalSetup(): Promise<void> {
  for (const [name, url] of [["dashboard", "http://localhost:3100/config/login"], ["API", "http://127.0.0.1:8100/health"]]) {
    try {
      const res = await fetch(url)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
    } catch (e) {
      throw new Error(`The harness ${name} isn't answering at ${url} (${(e as Error).message}). Run e2e\\harness.cmd up first.`)
    }
  }
}
