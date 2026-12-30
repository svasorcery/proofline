// Replay only the frozen, synthetic input plans in disposable, offline Chromium contexts.
// No timer, browser storage or participant session is exported by this runner.
const { chromium } = require("../../../frontend/node_modules/playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const workdir = process.argv[2];
const read = (file) => JSON.parse(fs.readFileSync(file, "utf8"));
const plans = read(path.join(workdir, "plans.json"));

async function apply(page, step) {
  const { tag, index, text } = step;
  const widget = page
    .locator(
      "#work button, #work summary, #work textarea, #work input, #work select",
    )
    .nth(index);
  assert.equal(await widget.evaluate((el) => el.tagName), tag);
  if (step.action === "click") {
    assert.equal(await widget.textContent(), text);
    await widget.click();
  } else {
    assert.equal(step.action, "input");
    if (tag === "SELECT") await widget.selectOption(text);
    else if (typeof text === "boolean") await widget.setChecked(text);
    else {
      await widget.fill(text);
      await widget.blur();
    }
  }
}

// Verify actual UI changes independently of the instructions sent to the browser.
async function play(browser, group, version) {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(7500);
    await page.goto(
      pathToFileURL(path.resolve(workdir, "operator-" + group + ".html")).href,
    );
    await page.evaluate(() => {
      const area = document.querySelector("#work");
      window.activity = [];
      // Chromium may fire several input events for a multi-line paste. Measure
      // one committed field change, irrespective of typing or paste length.
      for (const name of ["click", "change"])
        area.addEventListener(
          name,
          (e) => {
            const el = e.target;
            if (
              !el.matches(
                name === "click" ? "button,summary" : "textarea,input,select",
              )
            )
              return;
            window.activity.push({
                action: name === "change" ? "input" : name,
              tag: el.tagName,
              text:
                name === "click"
                  ? el.textContent
                  : el.type === "checkbox"
                    ? el.checked
                    : el.value,
            });
          },
          true,
        );
    });
    const button = (name) => page.getByRole("button", { name, exact: true });
    const rows = [];
    for (const trial of plans.filter((t) => t.group === group)) {
      await button("Открыть обращение").click();
      const plan = trial[version];
      for (const step of plan) await apply(page, step);
      const extras = version === "current" ? trial.extras : [];
      for (const step of extras) {
        if (step.action === "input") {
          const field = page.locator("#work textarea").nth(step.quote);
          assert.equal(await field.inputValue(), step.was);
          await field.fill(step.text);
          await field.blur();
        } else {
          await button(step.text).nth(step.quote).click();
        }
      }
      await button("Сохранить решение").click();
      const actions = await page.evaluate(() => window.activity.splice(0));
      const expected = [...plan, ...extras, trial.save].map(
        ({ action, tag, text }) => ({ action, tag, text }),
      );
      assert.deepEqual(actions, expected);
      rows.push({
        case_id: trial.case_id,
        arm: trial.arm,
        actions: actions.length,
      });
    }
    const downloading = page.waitForEvent("download");
    await button("Скачать результаты").click();
    const file = await downloading;
    const session = read(await file.path());
    assert.equal(session.interrupted, false);
    assert.equal(session.rows.length, rows.length);
    return rows.map(({ case_id, arm, actions }, i) => {
      const row = session.rows[i];
      assert.equal(row.case_id, case_id);
      assert.equal(row.arm, arm);
      return { case_id, arm, actions, opened: row.opened, card: row.card };
    });
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const result = {};
    for (const version of ["previous", "current"]) {
      result[version] = [];
      for (const group of ["A", "B", "C"]) {
        result[version].push(...(await play(browser, group, version)));
        console.log(version, group, "verified");
      }
    }
    fs.writeFileSync(
      path.join(workdir, "observed.json"),
      JSON.stringify(result),
      { flag: "wx" },
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
