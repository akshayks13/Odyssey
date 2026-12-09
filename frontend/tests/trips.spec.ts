import { expect, test } from "@playwright/test";

test("planning survives a refresh and is listed among saved trips", async ({ page }) => {
  await page.goto("/");
  const prompt = page.getByRole("textbox", { name: "Describe your trip" });
  await page.getByRole("button", { name: "Kerala with friends" }).click();
  await expect(prompt).toHaveValue(/5 days in Kerala/);
  await expect(page.getByText("Enter trip details", { exact: true })).toHaveCount(0);
  await prompt.fill("5 day trip to Kerala for 2 people, budget 50000, love nature.");
  await page.getByRole("button", { name: "Plan trip" }).click();
  await expect(page).toHaveURL(/\/plan\//);
  const original = page.url();
  await page.reload();
  await expect(page.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "Trip map" })).toBeVisible();
  await page.reload();
  await expect(page.getByText("Ready to review")).toBeVisible();
  await page.getByText("Planning progress", { exact: true }).click();
  const progress = page.locator("details").filter({ hasText: "Planning progress" });
  await expect(progress.getByText(/parsed request/i)).toBeVisible();
  await expect(progress.getByText("Done", { exact: true }).first()).toBeVisible();
  await page.goto("/trips");
  await expect(page.locator(`a[href="${new URL(original).pathname}"]`)).toBeVisible();
});

test("Odyssey homepage navigation reveals the feature and planning sections", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Odyssey", exact: true })).toBeVisible();
  const navigation = page.getByRole("navigation", { name: "Main" });
  await navigation.getByRole("link", { name: "Features" }).click();
  await expect(page).toHaveURL(/#features$/);
  await expect(page.getByRole("heading", { name: "What you get" })).toBeInViewport();
  await navigation.getByRole("link", { name: "How it works" }).click();
  await expect(page).toHaveURL(/#how-it-works$/);
  await expect(page.getByRole("heading", { name: "How it works" })).toBeInViewport();
  await page.getByRole("link", { name: "Start planning" }).click();
  await expect(page).toHaveURL(/#plan$/);
  await expect(page.getByRole("textbox", { name: "Describe your trip" })).toBeInViewport();
});

test("clarification survives a reload", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Describe your trip" }).fill("plan something nice for me");
  await page.getByRole("button", { name: "Plan trip" }).click();
  await expect(page.getByLabel("Where would you like to go?")).toBeVisible();
  await page.reload();
  const answer = page.getByLabel("Where would you like to go?");
  await expect(answer).toBeVisible();
  await answer.fill("Kerala");
  await page.getByRole("button", { name: "Continue planning" }).click();
  await expect(page.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
});

test("sample ownership and an editable budget change", async ({ page, browser }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "See a sample trip" }).click();
  await expect(page.getByText("Ready to review")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Change or ask about this trip" })).toBeVisible();
  const progress = page.locator("details").filter({ hasText: "Planning progress" });
  await expect(progress.getByText("This sample opens a saved itinerary.", { exact: false })).toBeVisible();
  await expect(progress.getByRole("list", { name: "Planner stages" }).getByRole("listitem")).toHaveCount(6);
  await page.getByRole("button", { name: "Find cheaper stays" }).click();
  await expect(page.getByRole("textbox", { name: "Ask a question or describe a trip change" })).toHaveValue("Find cheaper stays");
  const privateUrl = page.url();
  const guest = await browser.newPage();
  await guest.goto(privateUrl);
  await expect(guest.getByText("Trip not found.", { exact: true })).toBeVisible();
  await guest.close();
  await page.getByRole("button", { name: "Cut budget 30%" }).click();
  await expect(page.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/\/ ₹28,000/)).toBeVisible();
  await page.reload();
  await expect(page.getByText("Ready to review")).toBeVisible();
  await page.getByText("Planning progress", { exact: true }).click();
  await expect(progress.getByText("Done", { exact: true }).first()).toBeVisible();
  await expect(progress.getByText("Skipped", { exact: true }).first()).toBeVisible();

  await page.getByText("Manage trip", { exact: true }).click();
  await page.getByRole("button", { name: "Create view-only link" }).click();
  const share = page.getByRole("textbox", { name: "Anyone with this link can view the itinerary for seven days." });
  await expect(share).toBeVisible();
  const viewer = await browser.newPage();
  await viewer.goto(await share.inputValue());
  await expect(viewer.getByRole("heading", { name: "Trip map" })).toBeVisible();
  await expect(viewer.getByRole("textbox", { name: "Ask a question or describe a trip change" })).toHaveCount(0);
  await page.getByRole("button", { name: "Revoke link" }).click();
  await expect(page.getByText("Share link revoked.")).toBeVisible();
  await viewer.reload();
  await expect(viewer.getByText("Share link not found or expired.")).toBeVisible();
  await viewer.close();
});

test("retry remains available after a failed run and reload", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Describe your trip" }).fill("Test a retryable request");
  await page.getByRole("button", { name: "Plan trip" }).click();
  await expect(page.getByText("Planning interrupted")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Retry this run" }).click();
  await expect(page.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
});

test("day filters, map selection, and saved alternatives work on the sample", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator('link[rel="icon"][type="image/svg+xml"]')).toHaveAttribute("href", /icon\.svg/);
  await expect(page.locator("body")).toHaveCSS("font-family", /Source Sans 3 Variable/);
  await page.getByRole("button", { name: "See a sample trip" }).click();
  await expect(page.getByText("Ready to review")).toBeVisible();
  await page.getByRole("combobox", { name: "Map day" }).selectOption("2");
  const mapLinks = page.locator('[aria-label="Stops on the map"]').getByRole("button");
  await mapLinks.first().click();
  await expect(mapLinks.first()).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: /^Day 2/, expanded: true })).toHaveCount(1);
  await page.getByText("Alternative & saved places", { exact: true }).click();
  const save = page.getByRole("button", { name: /^Save / }).first();
  const place = (await save.getAttribute("aria-label"))!.replace("Save ", "");
  await save.click();
  await page.reload();
  await page.getByText("Alternative & saved places", { exact: true }).click();
  await expect(page.getByRole("button", { name: `Unsave ${place}` })).toHaveAttribute("aria-pressed", "true");
});

test("trip check, schedule preview, directions, and exports work from the sample", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "See a sample trip" }).click();
  await expect(page.getByRole("link", { name: "Get directions", exact: true })).toHaveAttribute("href", /google\.com\/maps\/dir/);
  await page.getByText(/Stops to verify/).click();
  const firstCheck = page.getByRole("checkbox", { name: /Eravikulam National Park/ });
  await firstCheck.check();
  await page.reload();
  await page.getByText(/Stops to verify/).click();
  await expect(firstCheck).toBeChecked();

  await page.getByText("Calendar export and time zones").click();
  await page.getByLabel("Munnar time zone").fill("Asia/Kolkata");
  await page.getByLabel("Thekkady time zone").fill("Asia/Kolkata");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: /Download calendar/ }).click();
  const calendar = await (await download).createReadStream();
  let contents = "";
  for await (const chunk of calendar) contents += chunk;
  expect(contents).toContain("DTSTART:20261005T033500Z");
  expect(contents).toContain("SUMMARY:Eravikulam National Park");

  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("heading", { name: "Odyssey itinerary" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Trip map" })).toBeHidden();
  await page.emulateMedia({ media: "screen" });

  const editor = page.getByRole("region", { name: "Edit schedule" });
  await editor.getByLabel("Change", { exact: true }).selectOption("remove");
  await editor.getByLabel("Stop", { exact: true }).selectOption("llm-tea-plantation-tour");
  await editor.getByRole("button", { name: "Preview change" }).click();
  await expect(editor.getByText(/Preview · Removed Tea Plantation Tour/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Must visit Tea Plantation Tour" })).toBeVisible();
  await page.reload();
  await expect(editor.getByRole("button", { name: "Apply change" })).toBeVisible();
  await editor.getByRole("button", { name: "Apply change" }).click();
  await expect(page.getByText("Removed Tea Plantation Tour", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Must visit Tea Plantation Tour" })).toHaveCount(0);
});

test("a transfer keeps its current option and previews a switch before saving", async ({ page }) => {
  await page.route("**/transport-options?*", async (request) => {
    const current = { mode: "road", vehicle: "taxi", cost_inr: 2500, journey_hours: 2.6, available: true };
    await request.fulfill({ json: { current, alternatives: [] } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "See a sample trip" }).click();
  await page.getByRole("button", { name: /^Day 3.*Thekkady/ }).click();
  await page.getByText("Compare options", { exact: true }).click();
  await page.getByRole("button", { name: "Show estimates" }).click();
  await expect(page.getByText("In your plan", { exact: true })).toBeVisible();
  await expect(page.getByText("There are no usable alternative estimates for this transfer.")).toBeVisible();
  await page.unroute("**/transport-options?*");
  await page.reload();
  await page.getByRole("button", { name: /^Day 3.*Thekkady/ }).click();
  const comparison = page.locator("details").filter({ has: page.getByText("Compare options", { exact: true }) });
  await comparison.getByText("Compare options", { exact: true }).click();
  await comparison.getByRole("button", { name: "Show estimates" }).click();
  await expect(comparison.getByText("In your plan", { exact: true })).toBeVisible();
  await comparison.getByRole("button", { name: "Preview train" }).click();
  await expect(comparison.getByText(/Preview · Changed Munnar → Thekkady to train/)).toBeVisible();
  await expect(comparison.getByText(/Estimated cost change/)).toBeVisible();
  await page.reload();
  await comparison.getByRole("button", { name: "Apply change" }).click();
  await expect(page.getByText(/rail · About 2.8h/)).toBeVisible();
  await expect(comparison.getByRole("button", { name: "Apply change" })).toHaveCount(0);
});
