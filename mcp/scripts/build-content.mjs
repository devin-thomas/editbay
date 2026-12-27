import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, realpathSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
const root = realpathSync(fileURLToPath(new URL("../../", import.meta.url)));
/** @param {...string} args */
const git = (...args) => execFileSync("git", ["-C", root, ...args], { encoding: "utf8", maxBuffer: 8 * 1024 * 1024 });
/** @param {string} path */
export function isPublishedPath(path) {
  return path === "README.md" || path === "mcp/README.md" || /^docs\/[A-Z-]+\.md$/.test(path) || /^skills\/[a-z0-9-]+\/(SKILL\.md|references\/[a-z0-9-]+\.md)$/.test(path) || /^tools\/[a-z0-9_]+\.py$/.test(path);
}
export function buildContent() {
  if (realpathSync(git("rev-parse", "--show-toplevel").trim()) !== root) throw new Error("Build only from a standalone public checkout, not a folder inside another repository");
  if (git("status", "--porcelain", "--untracked-files=all").trim()) throw new Error("Commit the reviewed public files before building; working tree is dirty");
  const revision = git("rev-parse", "HEAD").trim();
  const committed = git("ls-tree", "-r", "--name-only", "-z", revision).split("\0").filter(Boolean);
  if (!committed.includes("LICENSE") || committed.some((path) => path.startsWith("publication/"))) throw new Error("Build from a checkout of the published repository");
  const documents = committed.filter(isPublishedPath).map((path) => {
    const text = git("show", `${revision}:${path}`);
    const tool = /^tools\/([a-z0-9_]+\.py)$/.exec(path)?.[1] ?? null;
    const title = tool ?? /^# (.+)$/m.exec(text)?.[1] ?? path;
    const skill = /^skills\/([^/]+)\/SKILL\.md$/.exec(path)?.[1] ?? null;
    const description = skill === null ? "" : /^description: (.+)$/m.exec(text)?.[1]?.replace(/^"(.*)"$/, "$1");
    if (skill !== null && !description) throw new Error(`Missing description: ${path}`);
    const toolDescription = tool === null ? "" : /^(?:#.*\n)*"""\s*(.+?)(?:\n|""")/.exec(text)?.[1]?.trim();
    if (tool !== null && !toolDescription) throw new Error(`Missing docstring: ${path}`);
    return { path, title, skill, tool, description: description || toolDescription || "", text, sha256: createHash("sha256").update(text).digest("hex") };
  });
  if (!documents.some((document) => document.skill === "video-director")) throw new Error("Missing entry skill");
  const directory = new URL("../src/generated/", import.meta.url);
  mkdirSync(directory, { recursive: true });
  writeFileSync(new URL("content.json", directory), `${JSON.stringify({ revision, documents })}\n`);
  console.log(`Bundled ${documents.length} documents from public commit ${revision}`);
}
if (process.argv[1] === fileURLToPath(import.meta.url)) buildContent();
