// Read-only sanity check against a running local Arena. No experiments are launched.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  executablePath: process.env.ARENA_BROWSER || "C:/Program Files/Google/Chrome/Application/chrome.exe",
  headless: true,
  args: ["--enable-unsafe-swiftshader", "--disable-background-networking"],
});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const btn = (name) => page.getByRole("button", { name, exact: true });
  await page.goto("http://127.0.0.1:8765", { waitUntil: "networkidle" });
  await btn("Датасеты").click();
  await page
    .locator(".catalog section")
    .filter({ hasText: "demo" })
    .first()
    .getByText("Открыть в 3D")
    .click();
  await page.locator("canvas").first().waitFor();
  await btn("Каркас").click();
  assert.equal(await btn("Каркас").getAttribute("aria-pressed"), "true");
  await btn("Срез").click();
  await btn("X").click();
  await page.getByLabel("Глубина среза").fill("30");
  await page.getByTitle("Поменять сторону среза").click();
  await page.getByLabel("Посмотреть отдельно").selectOption("p0");
  await page.locator(".isolatedHead").waitFor();
  assert.equal(await page.locator("canvas").count(), 1);
  await page.getByLabel("Отдельный компонент").selectOption("p1");
  await page.getByTitle("Вернуться к общему виду").click();
  await btn("Срез").click();
  await btn("Каркас").click();
  await btn("Эталон").click();
  await page.locator("canvas").first().waitFor();
  await btn("На входе").click();
  await page.getByTitle("Видимость детали").first().click();
  await btn("Новый запуск").click();
  await page.getByRole("dialog").waitFor();
  await page.locator("form select").nth(1).selectOption("");
  await page.getByLabel("Количество сборок").fill("1");
  await page.getByRole("button", { name: /Передвинуть раньше Qwen/ }).click();
  assert.match(await page.locator(".runSequence").innerText(), /1\. Qwen/);
  assert.match(await page.locator("form footer").innerText(), /2 · всего попыток/);
  await btn("Закрыть").click();
  await page.setViewportSize({ width: 390, height: 900 });
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
  console.log("Arena browser smoke test passed");
} finally {
  await browser.close();
}
