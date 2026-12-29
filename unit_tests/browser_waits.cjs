// Playwright's page.waitForFunction does not await a Promise returned by the predicate:
// an async predicate is a truthy Promise, so the wait resolves immediately. Poll with
// page.evaluate (which awaits) for page state that needs IndexedDB, service workers, etc.
async function waitForAsync(page, predicate, arg = null, { timeout = 30000, interval = 50, describe = null } = {}) {
  const deadline = Date.now() + timeout;
  let lastError = null;
  for (;;) {
    try {
      if (await page.evaluate(predicate, arg)) return;
      lastError = null;
    } catch (error) {
      // A navigation can destroy the execution context mid-poll; retry until the deadline.
      if (!/Execution context was destroyed|Target closed|navigation/i.test(String(error?.message))) throw error;
      lastError = error;
    }
    if (Date.now() >= deadline) {
      let state = '';
      if (describe) {
        try { state = ' state=' + JSON.stringify(await page.evaluate(describe, arg)); }
        catch (error) { state = ' state unavailable: ' + error.message; }
      }
      throw new Error(`waitForAsync: Timeout ${timeout}ms exceeded` + (lastError ? ` (${lastError.message})` : '') + state);
    }
    await new Promise(resolve => setTimeout(resolve, interval));
  }
}

// Where the element is once it has stopped moving inside the window. A panel that was just shown still
// grows above it, and a press on where it used to be, or outside the window, reaches nothing.
async function settledBox(page, locator, { timeout = 5000 } = {}) {
  const deadline = Date.now() + timeout;
  for (let last = null; ;) {
    await locator.evaluate(node => node.scrollIntoView({ block: 'center', behavior: 'instant' }));
    await page.waitForTimeout(100);
    const box = await locator.boundingBox(), { width, height } = page.viewportSize();
    const x = box && box.x + box.width / 2, y = box && box.y + box.height / 2;
    if (box && last && box.x === last.x && box.y === last.y && x > 0 && x < width && y > 0 && y < height) return box;
    if (Date.now() >= deadline) throw new Error('press: the element never settled inside the window: ' + JSON.stringify(box));
    last = box;
  }
}

// A person's press lasts long enough for the page to replace or move the button before the release.
async function press(page, locator, { hold = 80 } = {}) {
  const box = await settledBox(page, locator);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down(); await page.waitForTimeout(hold); await page.mouse.up();
}

module.exports = { waitForAsync, press };
