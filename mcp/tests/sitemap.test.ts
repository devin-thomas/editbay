import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:net";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const site: string = "https://editbay.uppercut-labs.com";
const publicDir: string = fileURLToPath(new URL("../public/", import.meta.url));
const sitemapPath: string = join(publicDir, "sitemap.xml");
const robotsPath: string = join(publicDir, "robots.txt");
const headersPath: string = join(publicDir, "_headers");
const excludedPath: RegExp = /^\/(?:mcp|health|about\.json|docs(?:\/|$)|assets(?:\/|$)|brands(?:\/|$)|guides(?:\/|$)|llms\.txt|robots\.txt|sitemap\.xml|index(?:\.html)?)$/;

function walk(directory: string): string[] {
  const files: string[] = [];
  for (const name of readdirSync(directory)) {
    const path: string = join(directory, name);
    if (statSync(path).isDirectory()) files.push(...walk(path));
    else files.push(path);
  }
  return files;
}

function canonicalHtmlUrl(file: string): string {
  const relativePath: string = relative(publicDir, file).replaceAll("\\", "/");
  if (relativePath === "index.html") return `${site}/`;
  if (relativePath.endsWith("/index.html")) return `${site}/${relativePath.slice(0, -"index.html".length)}`;
  if (relativePath.endsWith(".html")) return `${site}/${relativePath.slice(0, -".html".length)}`;
  throw new Error(`Expected an HTML file, got ${relativePath}`);
}

function sitemapLocs(xml: string): string[] {
  return [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match: RegExpMatchArray): string => match[1] ?? "");
}

async function freePort(): Promise<number> {
  return await new Promise((resolve, reject) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      if (address === null || typeof address === "string") {
        server.close();
        reject(new Error("Expected a TCP port"));
        return;
      }
      const port: number = address.port;
      server.close((error) => error ? reject(error) : resolve(port));
    });
    server.on("error", reject);
  });
}

async function waitForSitemap(origin: string, timeoutMs: number): Promise<void> {
  const deadline: number = Date.now() + timeoutMs;
  let lastError: unknown;
  while (Date.now() < deadline) {
    try {
      const response: Response = await fetch(`${origin}/sitemap.xml`);
      if (response.ok) return;
      lastError = new Error(`sitemap status ${response.status}`);
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  throw lastError instanceof Error ? lastError : new Error("Preview did not serve /sitemap.xml");
}

async function withPreview(run: (origin: string) => Promise<void>): Promise<void> {
  const configured: string | undefined = process.env["EDITBAY_BASE_URL"];
  if (configured) {
    await run(new URL(configured).origin);
    return;
  }
  const port: number = await freePort();
  const origin: string = `http://127.0.0.1:${port}`;
  const mcpRoot: string = fileURLToPath(new URL("../", import.meta.url));
  const wrangler: string = join(mcpRoot, "node_modules/.bin/wrangler");
  const child: ChildProcess = spawn(wrangler, ["dev", "--ip", "127.0.0.1", "--port", String(port)], {
    cwd: mcpRoot,
    detached: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: process.env,
  });
  let output: string = "";
  child.stdout?.on("data", (chunk: Buffer) => { output += chunk.toString("utf8"); });
  child.stderr?.on("data", (chunk: Buffer) => { output += chunk.toString("utf8"); });
  try {
    await waitForSitemap(origin, 30000);
    await run(origin);
  } catch (error) {
    throw new Error(`${error instanceof Error ? error.message : String(error)}\n${output}`);
  } finally {
    if (child.pid !== undefined) {
      try { process.kill(-child.pid, "SIGTERM"); }
      catch { child.kill("SIGTERM"); }
    }
    child.stdout?.destroy();
    child.stderr?.destroy();
    await new Promise((resolve) => setTimeout(resolve, 250));
    if (child.pid !== undefined) {
      try { process.kill(-child.pid, "SIGKILL"); }
      catch { /* already stopped */ }
    }
  }
}

function parseSitemap(xml: string): { root: string; xmlns: string; locs: string[] } {
  const parsed: string = execFileSync("python3", ["-c", `
import json, sys, xml.etree.ElementTree as ET
root = ET.fromstring(sys.stdin.read())
ns = ""
tag = root.tag
if tag.startswith("{"):
    ns, tag = tag[1:].split("}", 1)
locs = [node.text or "" for node in root.findall(f".//{{{ns}}}loc" if ns else ".//loc")]
json.dump({"root": tag, "xmlns": ns, "locs": locs}, sys.stdout)
`], { encoding: "utf8", input: xml, stdio: ["pipe", "pipe", "pipe"] });
  return JSON.parse(parsed) as { root: string; xmlns: string; locs: string[] };
}

test("sitemap.xml is a valid urlset of canonical public HTML routes", (): void => {
  const xml: string = readFileSync(sitemapPath, "utf8");
  assert.match(xml, /^<\?xml version="1\.0" encoding="UTF-8"\?>\n/);
  assert.match(xml, /<urlset xmlns="http:\/\/www\.sitemaps\.org\/schemas\/sitemap\/0\.9">/);
  const parsed = parseSitemap(xml);
  assert.equal(parsed.root, "urlset");
  assert.equal(parsed.xmlns, "http://www.sitemaps.org/schemas/sitemap/0.9");
  const htmlRoutes: string[] = walk(publicDir).filter((path: string): boolean => path.endsWith(".html")).map(canonicalHtmlUrl).sort();
  assert.deepEqual(htmlRoutes, [`${site}/`]);
  assert.deepEqual([...parsed.locs].sort(), htmlRoutes);
  assert.deepEqual([...sitemapLocs(xml)].sort(), htmlRoutes);
  for (const loc of parsed.locs) {
    const url: URL = new URL(loc);
    assert.equal(url.origin, site);
    assert.equal(url.protocol, "https:");
    assert.equal(excludedPath.test(url.pathname), false, loc);
  }
  for (const path of ["/mcp", "/health", "/about.json", "/docs/README.md", "/assets/showcase.css", "/llms.txt", "/robots.txt", "/sitemap.xml", "/guides/start.md", "/index.html"]) {
    assert.equal(parsed.locs.includes(`${site}${path}`), false, path);
  }
});

test("malformed sitemap XML is rejected", (): void => {
  assert.throws(() => parseSitemap("<urlset><url><loc>https://editbay.uppercut-labs.com/</loc></url>"));
});

test("robots.txt keeps existing rules and points at the sitemap", (): void => {
  const robots: string = readFileSync(robotsPath, "utf8");
  assert.match(robots, /^User-agent: \*\nAllow: \/\n/m);
  assert.match(robots, /^Sitemap: https:\/\/editbay\.uppercut-labs\.com\/sitemap\.xml$/m);
  assert.doesNotMatch(robots, /noindex/i);
});

test("public HTML pages stay indexable and sitemap Content-Type is declared", (): void => {
  const htmlFiles: string[] = walk(publicDir).filter((path: string): boolean => path.endsWith(".html"));
  assert.ok(htmlFiles.length >= 1);
  for (const file of htmlFiles) {
    const html: string = readFileSync(file, "utf8");
    assert.doesNotMatch(html, /noindex/i, file);
    assert.match(html, /<link rel="canonical" href="https:\/\/editbay\.uppercut-labs\.com\/"/);
  }
  const headers: string = readFileSync(headersPath, "utf8");
  assert.match(headers, /\/sitemap\.xml\n {2}Content-Type: application\/xml; charset=utf-8/);
});

test("preview serves sitemap.xml and robots.txt with the expected HTTP responses", async (): Promise<void> => {
  await withPreview(async (origin: string): Promise<void> => {
    const sitemapResponse: Response = await fetch(`${origin}/sitemap.xml`);
    assert.equal(sitemapResponse.status, 200);
    assert.equal(sitemapResponse.headers.get("content-type"), "application/xml; charset=utf-8");
    const xml: string = await sitemapResponse.text();
    const parsed = parseSitemap(xml);
    assert.equal(parsed.root, "urlset");
    assert.equal(parsed.xmlns, "http://www.sitemaps.org/schemas/sitemap/0.9");
    assert.deepEqual([...parsed.locs].sort(), [`${site}/`]);
    for (const loc of parsed.locs) {
      const page: Response = await fetch(new URL(new URL(loc).pathname, origin));
      assert.equal(page.status, 200, loc);
      assert.match(page.headers.get("content-type") ?? "", /^text\/html\b/);
      assert.doesNotMatch(await page.text(), /noindex/i);
    }
    const robotsResponse: Response = await fetch(`${origin}/robots.txt`);
    assert.equal(robotsResponse.status, 200);
    const robots: string = await robotsResponse.text();
    assert.match(robots, /^User-agent: \*\nAllow: \/\n/m);
    assert.match(robots, /^Sitemap: https:\/\/editbay\.uppercut-labs\.com\/sitemap\.xml$/m);
    const missing: Response = await fetch(`${origin}/sitemap-missing.xml`);
    assert.equal(missing.status, 404);
    const redirected: Response = await fetch(`${origin}/index.html`, { redirect: "manual" });
    assert.equal(redirected.status, 307);
  });
});
