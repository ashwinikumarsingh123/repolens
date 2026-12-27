import { expect, test, type Page } from "@playwright/test";
import type {
  AnalyzeProgress,
  AnalyzeResponse,
  GraphPayload,
  RepositoryReport,
  RepositorySummary,
} from "../lib/api";

const api = "/api";

async function openHome(page: Page) {
  const recent = page.waitForResponse(api + "/repos?limit=12", { timeout: 20_000 });
  await page.goto("/");
  await expect(page.getByText("API online")).toBeVisible();
  const repos: RepositorySummary[] = await (await recent).json();
  await expect(page.locator('a[href^="/repos/"]')).toHaveCount(repos.length);
  return repos;
}

async function analyze(page: Page, url: string) {
  const response = page.waitForResponse(api + "/repos/analyze", { timeout: 30_000 });
  await page.getByLabel("GitHub repository URL").fill(url);
  const button = page.getByRole("button", { name: "Analyze repo" });
  await expect(button).not.toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await button.click();
  const post = await response;
  expect(post.ok()).toBeTruthy();
  expect(post.request().postDataJSON()).toEqual({ repo_url: url });
  const result: AnalyzeResponse = await post.json();
  console.log(url, result);
  return result;
}

async function checkReport(page: Page, id: string) {
  await expect(page).toHaveURL("/repos/" + id);
  const [reportResponse, graphResponse] = await Promise.all([
    page.request.get(api + "/repos/" + id),
    page.request.get(api + "/repos/" + id + "/graph"),
  ]);
  expect(reportResponse.ok()).toBeTruthy();
  expect(graphResponse.ok()).toBeTruthy();
  const report: RepositoryReport = await reportResponse.json();
  const graph: GraphPayload = await graphResponse.json();
  await expect(page.locator("h1")).toHaveText(report.owner + "/" + report.name);
  await expect(page.getByText(report.overall_score + " / 100", { exact: true })).toBeVisible();
  await expect(page.getByText(report.commit_sha.slice(0, 7), { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "View on GitHub" })).toHaveAttribute("href", report.url);
  for (const { title } of report.top_fixes) {
    await expect(page.getByText(title, { exact: true }).first()).toBeVisible();
  }
  if (report.hotspots.length) {
    const { path, start_line, end_line } = report.hotspots[0];
    await expect(page.getByText(`${path}:${start_line}–${end_line}`).first()).toBeVisible();
  }
  await expect(
    page.getByText(report.ai_summary?.model ?? "No grounded AI summary available", { exact: true }),
  ).toBeVisible();
  if (report.ai_summary) {
    await expect(page.getByText(report.ai_summary.executive_summary, { exact: true })).toBeVisible();
  }
  if (report.all_findings.length) {
    await page.locator("summary").click();
    await expect(page.locator("details li")).toHaveCount(report.all_findings.length);
  }
  if (!report.files.length) await expect(page.getByText("No file metrics were returned.")).toBeVisible();
  if (!graph.nodes.length)
    await expect(page.getByText("No files were returned for the dependency graph.")).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(report.files.length);
  await expect(page.locator(".react-flow__node")).toHaveCount(graph.nodes.length);
  await expect(page.locator(".react-flow__edge")).toHaveCount(graph.edges.length);
  await expect(page.locator("main")).not.toContainText("[object Object]");
  return { report, graph };
}

test.afterEach(async ({ page }) => {
  expect((await page.pageErrors()).map((error) => error.message)).toEqual([]);
  const errors = (await page.consoleMessages()).filter((msg) => msg.type() === "error");
  expect(errors.map((msg) => msg.text())).toEqual([]);
});

// Set REPOLENS_FRESH_URL to a public repository outside the cache to exercise a new job.
const freshUrl = process.env.REPOLENS_FRESH_URL;
test(
  freshUrl ? "stream a new job, then reopen it from cache" : "open a cached report without a job stream",
  async ({ page }) => {
    const streams: string[] = [];
    page.on("request", (req) => {
      if (req.resourceType() === "eventsource") streams.push(req.url());
    });
    const recent = await openHome(page);
    const url = freshUrl || recent[0]?.url;
    expect(url, "No cached reports. Provide REPOLENS_FRESH_URL for the first run.").toBeTruthy();
    let id = recent[0]?.id;

    if (freshUrl) {
      const client = await page.context().newCDPSession(page);
      await client.send("Network.enable");
      const events: AnalyzeProgress[] = [];
      client.on("Network.eventSourceMessageReceived", (event) => {
        if (event.eventName === "progress") events.push(JSON.parse(event.data));
      });
      const job = await analyze(page, url);
      expect(job.cached).toBe(false);
      expect(job.job_id).toBeTruthy();
      id = job.repo_id;
      const bar = page.getByRole("progressbar");
      await expect(bar).toBeVisible();
      await expect(bar).toHaveAttribute("aria-valuetext", /.+/);
      await expect(page).toHaveURL("/repos/" + id, { timeout: 180_000 });
      console.log(
        "Stream",
        events.map(({ stage, percent }) => stage + " " + percent + "%"),
      );
      expect(events.at(-1)).toMatchObject({ stage: "ready", repo_id: id, percent: 100 });
      expect(streams).toEqual([new URL(api + "/jobs/" + job.job_id + "/stream", page.url()).href]);
      await checkReport(page, id);
      await page.getByRole("link", { name: "All repositories" }).click();
      await expect(page.locator(`a[href="/repos/${id}"]`)).toBeVisible();
    }

    const cached = await analyze(page, url);
    expect(cached).toEqual({ job_id: null, repo_id: id, cached: true });
    await checkReport(page, id);
    expect(streams).toHaveLength(freshUrl ? 1 : 0);
  },
);

test("recent report fits a phone, supports graph controls, search and sorting", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const recent = await openHome(page);
  const repo =
    recent.find((item) => item.primary_language && item.primary_language !== "unknown") ?? recent[0];
  expect(repo, "A completed repository is required").toBeTruthy();
  await page.locator(`a[href="/repos/${repo.id}"]`).click();
  const { report, graph } = await checkReport(page, repo.id);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);

  if (graph.nodes.length) {
    const nodes = page.locator(".react-flow__node");
    await expect(nodes.first()).toBeVisible();
    await page.getByRole("button", { name: "Zoom In" }).click();
    await page.getByRole("button", { name: "Fit View" }).click();
    await expect
      .poll(() =>
        nodes.evaluateAll((elements) => {
          const bounds = document.querySelector(".react-flow")!.getBoundingClientRect();
          const boxes = elements.map((node) => node.getBoundingClientRect());
          return boxes.every(
            (a) =>
              a.left >= bounds.left &&
              a.right <= bounds.right &&
              a.top >= bounds.top &&
              a.bottom <= bounds.bottom &&
              !boxes.some(
                (b) =>
                  a !== b && a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom,
              ),
          );
        }),
      )
      .toBe(true);
    await nodes.first().click();
    await expect(page.locator("aside")).toContainText(graph.nodes[0].data.path);
    await page.getByRole("button", { name: "Close file detail" }).click();
    await expect(page.locator("aside")).toHaveCount(0);
  }

  if (report.files.length) {
    const search = page.getByLabel("Search files");
    await search.fill(report.files[0].path);
    await expect(page.locator("tbody")).toContainText(report.files[0].path);
    const matches = report.files.filter((file) =>
      file.path.toLowerCase().includes(report.files[0].path.toLowerCase()),
    );
    await expect(page.locator("tbody tr")).toHaveCount(matches.length);
    await search.clear();
    await page.getByRole("button", { name: "LOC", exact: true }).click();
    const loc = await page.locator("tbody td:nth-child(3)").allTextContents();
    expect(loc).toEqual(
      report.files
        .map((file) => file.loc)
        .sort((a, b) => a - b)
        .map((n) => n.toLocaleString("en-US")),
    );
  }
});
