import { execSync } from "node:child_process";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const PAGES = ["/", "/incidents", "/approvals", "/chat", "/audit", "/config"];
const REGION = process.env.REGION_URL!;
const headers = { "X-API-Key": process.env.SMA_CLUSTER_API_KEY! };

test.describe.configure({ mode: "serial" }); // each test builds on the state the previous one left

let errors: string[] = [];
test.beforeEach(({ page }) => {
  errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
});
test.afterEach(() => expect(errors).toEqual([]));

test.beforeAll(async ({ request }) => {
  const now = Date.now() / 1000;
  const send = async (cluster: string, id: string, severity: string, category: string, summary: string, pod = "") => {
    const source = { cluster, node: "node-1", pod, service: pod && "checkout" };
    const event = { event_id: id, timestamp: now, type: "anomaly", severity, category, summary, source, metrics: { metric: category } };
    expect((await request.post(`${REGION}/api/v1/events`, { headers, data: { cluster_id: cluster, event } })).ok()).toBe(true);
    await request.post(`${REGION}/api/v1/heartbeat`, { headers, data: { cluster_id: cluster, status: "healthy", pending_events: 0 } });
  };
  await send("prod-eu", "e1", "critical", "pod", "Pod shop/checkout-a is in CrashLoopBackOff", "shop/checkout-a");
  await send("prod-us", "e2", "critical", "pod", "Pod shop/checkout-b is in CrashLoopBackOff", "shop/checkout-b");
  await send("prod-eu", "e3", "warning", "network", "network_percent at 82.0% (warning threshold 80.0%)");
});

const incident = (page: Page, text: string) => page.locator("summary", { hasText: text });

test("overview reports the critical incident", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "1 critical incident open" })).toBeVisible();
  await expect(page.getByText("2 of 2")).toBeVisible();
});

test("chat says when no model is connected, then works once it is", async ({ page, request }) => {
  await page.goto("/chat");
  await expect(page.getByText("The assistant is off")).toBeVisible();
  execSync(process.env.START_MODEL!);
  await expect.poll(async () => (await (await request.get("/api/v1/health")).json()).ai_enabled, { timeout: 30_000 }).toBe(true);
  await page.getByLabel("Your question").fill("hello");
  await page.keyboard.press("Enter");
  await expect(page.locator("strong", { hasText: "Model reply:" })).toBeVisible(); // markdown is rendered
  await page.getByLabel("Your question").fill("please roll back shop");
  await page.keyboard.press("Enter");
  await expect(page.getByText("APPROVAL REQUIRED")).toBeVisible();
});

for (const [name, width, theme] of [["desktop dark", 1280, "dark"], ["desktop light", 1280, "light"], ["phone", 320, "dark"]] as const) {
  test(`every page is accessible and fits: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 });
    await page.addInitScript((t) => localStorage.setItem("theme", t), theme);
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page.getByText("Loading")).toHaveCount(0);
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      expect(violations.map((v) => `${path} ${v.id}: ${v.nodes[0].target}`)).toEqual([]);
      expect(await page.locator("main").evaluate((m) => m.scrollWidth - m.clientWidth), `${path} overflows`).toBeLessThanOrEqual(0);
    }
  });
}

test("the phone menu opens, navigates and closes", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/");
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("dialog").getByRole("link", { name: "Approvals" }).click();
  await expect(page).toHaveURL("/approvals");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("approving asks for confirmation, and rejecting works", async ({ page }) => {
  await page.goto("/approvals");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("This changes demo/shop immediately.")).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("Rejected rollback_deploy on demo/shop.")).toBeVisible();
  await expect(page.getByText("Nothing is waiting for approval")).toBeVisible();
});

test("an incident opens by keyboard and can be closed", async ({ page }) => {
  await page.goto("/incidents");
  await incident(page, "checkout-a").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "2 events" })).toBeVisible();
  await page.getByRole("button", { name: "Close incident" }).click();
  await expect(page.getByText("Incident closed.")).toBeVisible();
  await expect(incident(page, "checkout-a")).toHaveCount(0);

  await page.goto("/audit");
  await page.getByRole("searchbox").fill("close dashboard:ana");
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await expect(page.locator("tbody tr")).toContainText("Close incident");
});

test("asking about an incident fills in the question without sending it", async ({ page }) => {
  await page.goto("/incidents");
  await incident(page, "network_percent").click();
  await page.getByRole("link", { name: "Ask the assistant" }).click();
  await expect(page.getByLabel("Your question")).toHaveValue(/network_percent/);
  await expect(page.getByText("Investigating…")).toHaveCount(0);
});

test("an outage keeps the last data and offers a retry", async ({ page }) => {
  await page.goto("/incidents");
  await expect(incident(page, "network_percent")).toBeVisible();
  await page.route("**/api/v1/incidents", (r) => r.fulfill({ status: 502, json: { error: "Monitoring API is unreachable" } }));
  await expect(page.getByText("Monitoring API is unreachable")).toBeVisible();
  await expect(incident(page, "network_percent")).toBeVisible();
  await page.unroute("**/api/v1/incidents");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Monitoring API is unreachable")).toHaveCount(0);
});
