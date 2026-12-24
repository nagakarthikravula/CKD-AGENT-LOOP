import { expect, test } from "@playwright/test";

const STAFF_EMAIL = process.env.PW_STAFF_EMAIL!;
const STAFF_PASSWORD = process.env.PW_STAFF_PASSWORD!;
const ADMIN_EMAIL = process.env.PW_ADMIN_EMAIL!;
const ADMIN_PASSWORD = process.env.PW_ADMIN_PASSWORD!;
const ARTIFACT_DIR =
  "C:/Users/ASUS/.gemini/antigravity/brain/594e1682-db4a-4a51-9315-879324a6f8ef";

test.describe("APP-PRE6-003 Automatic Assessment & Standalone UX Verification", () => {
  test("verifies automatic patient-record assessment, terminology, footer, centered About, and viewports", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/login");
    await page.getByLabel("Email Address").fill(STAFF_EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(STAFF_PASSWORD);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard/);

    // Role-specific staff footer
    await expect(page.locator("footer.prototype-footer")).toContainText(
      "Kidney Health Management · Patient Records · Clinical Monitoring · Assessment Management"
    );

    // Centered About page across viewports + screenshot capture
    await page.getByRole("link", { name: "About" }).click();
    await expect(page).toHaveURL(/\/staff\/about/);
    await expect(page.getByRole("heading", { name: /About/i }).first()).toBeVisible();
    await expect(page.locator("main .card").first()).toBeVisible();
    const aboutBox = await page.locator("main .card").first().boundingBox();
    expect(aboutBox).not.toBeNull();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_003_about_desktop_1280.png`,
      fullPage: true,
    });

    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_003_about_desktop_1920.png`,
      fullPage: true,
    });

    await page.setViewportSize({ width: 768, height: 1024 });
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_003_about_tablet_768.png`,
      fullPage: true,
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_003_about_mobile_390.png`,
      fullPage: true,
    });

    // Reset to desktop for clinical workflow verification
    await page.setViewportSize({ width: 1280, height: 800 });

    // Verify PatientDetailPage terminology & spacious observation modal
    await page.getByRole("link", { name: "Patients" }).click();
    await page.getByRole("link", { name: "View" }).first().click();
    await expect(page.getByRole("button", { name: "Edit Patient Details" }).first()).toBeVisible();
    await expect(page.getByText("Bulk Entry")).toHaveCount(0);

    await page.getByRole("button", { name: "Record Observations" }).click();
    await expect(page.getByRole("dialog", { name: "Record Clinical Observations" })).toBeVisible();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_003_observations_modal_1280.png`,
    });
    await page.getByRole("button", { name: "Close dialog" }).click();

    // Automatic patient-record-driven New Assessment workflow
    await page.getByRole("link", { name: "New Assessment" }).first().click();
    await expect(page).toHaveURL(/\/staff\/assessments\/new/);
    const firstOpt = await page.locator("#wizard-patient-select option").nth(1).getAttribute("value");
    expect(firstOpt).toBeTruthy();
    await page.locator("#wizard-patient-select").selectOption(firstOpt ?? "");

    await expect(page.getByText("3. Clinical Record Quality")).toBeVisible();
    await expect(page.getByText("4. Historical Availability Summary")).toBeVisible();
    await expect(page.getByText("5. Patient Medical History")).toBeVisible();
    await expect(page.getByText("6. Retrieved Latest Clinical Measurements")).toBeVisible();
    // Ensure manual per-parameter checkboxes are NOT present
    await expect(page.locator("table.data-table input[type='checkbox']")).toHaveCount(0);

    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_003_new_assessment_1280.png`,
      fullPage: true,
    });

    // Verify Clear / Change Patient works cleanly
    await page.getByRole("button", { name: "Clear / Change Patient" }).click();
    await expect(page.locator("#wizard-patient-select")).toHaveValue("");

    // Sign out and verify Admin footer
    await page.getByRole("button", { name: "Sign Out" }).click();
    await expect(page).toHaveURL(/\/login/);
    await page.getByLabel("Email Address").fill(ADMIN_EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(ADMIN_PASSWORD);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/admin\/dashboard/);
    await expect(page.locator("footer.prototype-footer")).toContainText(
      "Administration Portal · Staff Management · Access Control · Record Integrity"
    );
  });
});
