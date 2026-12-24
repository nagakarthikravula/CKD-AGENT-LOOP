import { expect, test } from "@playwright/test";

test.describe("Jatayuu CKD Package 5 Operational Workflows", () => {
  test("P5-W01..W07: worklist lifecycle, capacity persistence, analytics, profile/settings, about, status, and responsive layout", async ({
    page,
  }) => {
    const staffEmail = process.env.PW_STAFF_EMAIL!;
    const staffPassword = process.env.PW_STAFF_PASSWORD!;
    const newPassword = `${staffPassword}!New1`;

    await page.setViewportSize({ width: 1280, height: 800 });

    // Unauthenticated redirects
    await page.goto("/staff/worklist");
    await expect(page).toHaveURL(/\/login$/);
    await page.goto("/staff/analytics");
    await expect(page).toHaveURL(/\/login$/);

    // Approved staff login
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard$/);

    // P5-W01 & P5-W02: Worklist lifecycle & Capacity persistence
    await page.getByRole("link", { name: "Worklist", exact: true }).click();
    await expect(page).toHaveURL(/\/staff\/worklist$/);
    await expect(page.getByText("Operational Queue Only:")).toBeVisible();

    await page.getByLabel("Worklist capacity").selectOption("200");
    await expect(page.getByText("Worklist capacity updated to 200 active slots.")).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("Worklist capacity")).toHaveValue("200");

    await page.getByRole("button", { name: "Add Patient" }).click();
    await expect(page.getByRole("dialog", { name: "Add Patient to Worklist" })).toBeVisible();
    await page.getByLabel("Search Active Patients").fill("Playwright");
    await page.getByLabel("Operational Notes (Optional)").fill("P5 E2E Follow-up");
    await page.getByRole("button", { name: "Add to Worklist" }).click();
    await expect(page.getByText("P5 E2E Follow-up")).toBeVisible();
    await expect(page.getByText("Awaiting model")).toBeVisible();

    const firstRowStatus = page.locator("tbody select").first();
    await firstRowStatus.selectOption("IN_REVIEW");
    await expect(page.getByText("In Progress").first()).toBeVisible();

    await page.getByLabel("Search worklist").fill("P5 E2E Follow-up");
    await expect(page.locator("tbody tr")).toHaveCount(1);
    if (process.env.P5_SCREENSHOT_DIR) {
      await page.screenshot({ path: `${process.env.P5_SCREENSHOT_DIR}/p5_v2_desktop_worklist.png` });
    }

    await page.locator("tbody button[aria-label^='Remove ']").first().click();
    await expect(page.getByRole("dialog", { name: "Remove from Worklist" })).toBeVisible();
    await page.getByRole("button", { name: "Remove Item" }).click();
    await expect(page.getByText("Patient records remain preserved.")).toBeVisible();

    // P5-W03: Operational Analytics
    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page).toHaveURL(/\/staff\/analytics$/);
    await expect(page.getByText("Descriptive Operational Analytics Only:")).toBeVisible();
    await expect(page.getByText("Assessment Workflow Distribution")).toBeVisible();
    await expect(page.locator(".recharts-responsive-container").first()).toBeVisible();
    if (process.env.P5_SCREENSHOT_DIR) {
      await page.screenshot({ path: `${process.env.P5_SCREENSHOT_DIR}/p5_v2_desktop_analytics.png` });
    }
    await page.getByLabel("Analytics date range").selectOption("all");
    await expect(page.getByText("All recorded synthetic activity")).toBeVisible();

    // POLISH-03: System Status removed from clinical staff sidebar; About page remains
    await expect(page.getByRole("link", { name: "System Status" })).toHaveCount(0);

    await page.getByRole("link", { name: "About" }).click();
    await expect(page).toHaveURL(/\/staff\/about$/);
    await expect(page.getByText("Understanding Chronic Kidney Disease (CKD)")).toBeVisible();
    await expect(page.getByText("KDIGO").first()).toBeVisible();
    await expect(page.getByText(/Synthetic Research Prototype/)).toBeVisible();
    if (process.env.P5_SCREENSHOT_DIR) {
      await page.screenshot({ path: `${process.env.P5_SCREENSHOT_DIR}/ref_staff_about.png` });
    }

    // P5-W07 & POLISH-05: Mobile responsive check (390x844) with zero page horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/staff/worklist");
    await expect(page.getByText("Operational Queue Only:")).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth
    );
    expect(overflow).toBe(false);
    if (process.env.P5_SCREENSHOT_DIR) {
      await page.screenshot({ path: `${process.env.P5_SCREENSHOT_DIR}/p5_v2_mobile_worklist.png` });
    }
    await page.getByRole("button", { name: "Open navigation" }).click();
    await expect(page.getByRole("button", { name: "Close navigation" })).toBeVisible();
    await page.getByRole("button", { name: "Close navigation" }).click();
    await page.setViewportSize({ width: 1280, height: 800 });

    // P5-W04: Profile, Preferences & Password Change + Session Invalidation
    await page.getByRole("link", { name: "Profile & Settings" }).click();
    await expect(page).toHaveURL(/\/staff\/profile$/);
    await page.getByLabel("Display Name").fill("Dr. P5 Updated");
    await page.getByRole("button", { name: "Save Profile" }).click();
    await expect(page.getByText("Profile display name updated.")).toBeVisible();

    await page.getByLabel("Default List Page Size").selectOption("50");
    await page.getByRole("button", { name: "Save Preferences" }).click();
    await expect(page.getByText("Preferences saved to your account.")).toBeVisible();

    await page.getByLabel("Current Password", { exact: true }).fill(staffPassword);
    await page.getByLabel("New Password", { exact: true }).fill(newPassword);
    await page.getByLabel("Confirm New Password", { exact: true }).fill(newPassword);
    await page.getByRole("button", { name: "Update Password" }).click();
    await expect(page).toHaveURL(/\/login$/);

    // Old password rejected, new password succeeds
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByText("Invalid email or password.")).toBeVisible();

    await page.getByLabel("Password", { exact: true }).fill(newPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard$/);

    // Restore original password so downstream tests remain unaffected
    await page.getByRole("link", { name: "Profile & Settings" }).click();
    await page.getByLabel("Current Password", { exact: true }).fill(newPassword);
    await page.getByLabel("New Password", { exact: true }).fill(staffPassword);
    await page.getByLabel("Confirm New Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Update Password" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });
});
