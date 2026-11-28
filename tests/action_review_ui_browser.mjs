import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const require = createRequire(path.join(process.env.CODEX_NODE_MODULES, "package.json"));
const { chromium } = require("playwright");
const root = path.resolve(process.env.ACTION_REVIEW_ROOT || "runs/audits/annotation_handoff_v1_20261023/verified");
const qa = path.join(root, "ui_qa");
const browser = await chromium.launch({ headless: true, channel: "chrome" });
const checks = [];
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1050 }, acceptDownloads: true });
  const page = await context.newPage();
  const errors = [], remote = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => { if (/^https?:/.test(request.url())) remote.push(request.url()); });
  await page.goto(pathToFileURL(path.join(root, "ind/review.html")).href);
  await page.locator("#packetFile").setInputFiles(path.join(root, "ind/tasks.review.json"));
  await page.waitForFunction(() => document.querySelector("#progress").textContent.includes("9141"));
  assert.equal(await page.locator("#export").isDisabled(), true);
  const canvas = await page.locator("#scene").evaluate(element => {
    const data = element.getContext("2d").getImageData(0, 0, element.width, element.height).data;
    let actors = 0;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i] < 90 && data[i + 1] > 70 && data[i + 1] < 150 && data[i + 2] < 210) actors++;
    }
    return { width: element.width, height: element.height, actorPixels: actors };
  });
  assert.ok(canvas.actorPixels > 30, "Actual frozen actors must render, not only a blank canvas");
  await page.screenshot({ path: path.join(qa, "ind_desktop.png"), fullPage: true });
  checks.push({ name: "real_ind_frozen_observation_desktop", passed: true, canvas });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: path.join(qa, "ind_mobile.png"), fullPage: true });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  checks.push({ name: "mobile_no_horizontal_overflow", passed: true });
  const tampered = Buffer.from('{"schema_version":"changed-packet"}\n');
  await page.locator("#packetFile").setInputFiles({ name: "changed.json", mimeType: "application/json", buffer: tampered });
  await page.waitForFunction(() => document.querySelector("#message").textContent.includes("哈希不匹配"));
  checks.push({ name: "changed_packet_rejected", passed: true });

  const synthetic = path.join(qa, "synthetic_only/ui");
  await page.goto(pathToFileURL(path.join(synthetic, "review.html")).href);
  await page.locator("#annotator").fill("synthetic_browser_qa_only");
  await page.locator("#blinded").check();
  await page.locator("#packetFile").setInputFiles(path.join(synthetic, "tasks.review.json"));
  await page.waitForFunction(() => document.querySelector("#progress").textContent.includes(" / 8"));
  await page.locator('[name="action"][value="1"]').check();
  await page.locator('[name="risk"][value="0"]').check();
  await page.locator("#rationale").fill("Synthetic browser QA, not an actual human judgment.");
  await page.locator("#record").click();
  assert.match(await page.locator("#progress").textContent(), /1 \/ 8/);
  await page.locator("#next").click();
  await page.locator('[name="action"][value="1"]').check();
  await page.locator('[name="risk"][value="1"]').check();
  await page.locator("#rationale").fill("Synthetic conflicting profile judgment.");
  await page.locator("#record").click();
  assert.match(await page.locator("#message").textContent(), /不一致/);
  checks.push({ name: "risk_zero_and_profile_conflict_guard", passed: true });
  await page.locator("#unratable").check();
  await page.locator("#record").click();
  const downloadPromise = page.waitForEvent("download");
  await page.locator("#export").click();
  const download = await downloadPromise;
  const destination = path.join(qa, "synthetic_only_calibration_export.json");
  await download.saveAs(destination);
  const review = JSON.parse(await fs.readFile(destination, "utf8"));
  assert.equal(review.schema_version, "action_calibration_review_v1");
  assert.equal(review.tasks.length, 8);
  assert.equal(review.tasks[0].risk_label, 0);
  assert.equal(review.tasks[1].risk_label, null);
  assert.equal(review.drafts[review.tasks[1].task_id].unratable, true);
  checks.push({ name: "unratable_stays_null_and_export_is_calibration_only", passed: true });
  await page.locator("#annotator").fill("synthetic_second_identity");
  await page.locator("#blinded").focus();
  assert.match(await page.locator("#progress").textContent(), /0 \/ 8/);
  assert.equal(await page.locator("#blinded").isChecked(), false);
  await page.locator("#restore").click();
  assert.match(await page.locator("#message").textContent(), /没有此评审身份/);
  checks.push({ name: "reviewer_identity_change_does_not_copy_previous_judgments", passed: true });
  assert.deepEqual(errors, []);
  assert.deepEqual(remote, []);
  checks.push({ name: "no_browser_errors_or_remote_requests", passed: true });
  const report = { schema_version: "action_review_ui_browser_qa_v1", checks, passed: true,
    screenshots: ["ind_desktop.png", "ind_mobile.png"], actual_dataset_judgments_created: 0,
    judgment_fixture_scope: "synthetic_qa_only_not_human_annotations" };
  await fs.writeFile(path.join(qa, "browser_qa.json"), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
} finally {
  await browser.close();
}
