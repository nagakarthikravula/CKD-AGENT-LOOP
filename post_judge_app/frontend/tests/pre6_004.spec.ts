import { expect, test } from "@playwright/test";

const STAFF_EMAIL = process.env.PW_STAFF_EMAIL!;
const STAFF_PASSWORD = process.env.PW_STAFF_PASSWORD!;
const ARTIFACT_DIR =
  "C:/Users/ASUS/.gemini/antigravity/brain/594e1682-db4a-4a51-9315-879324a6f8ef";

test.describe("APP-PRE6-004 Unified Clinical Forms, Validation, Readiness & Viewports", () => {
  test("verifies patient details validation, equal 2-col unified forms, unit validation, previous refs, readiness panel, and 7 viewports", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/login");
    await page.getByLabel("Email Address").fill(STAFF_EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(STAFF_PASSWORD);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard/);

    // 1. Navigate to New Patient Registration -> Step 1: Patient Details
    await page.goto("/staff/patients/new");
    await expect(page).toHaveURL(/\/staff\/patients\/new/);

    // Equal desktop column check on Step 1
    const nameBox = await page.locator("#wiz-name").boundingBox();
    const ageBox = await page.locator("#wiz-age").boundingBox();
    expect(nameBox).not.toBeNull();
    expect(ageBox).not.toBeNull();
    expect(Math.abs((nameBox?.width ?? 0) - (ageBox?.width ?? 0))).toBeLessThan(8);

    // Verify invalid single-letter and numeric-only name rejections + focus
    await page.locator("#wiz-name").fill("A");
    await page.locator("#wiz-age").fill("45");
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    await expect(page.getByText("Enter a patient name containing at least two letters.")).toBeVisible();
    await expect(page.locator("#wiz-name")).toBeFocused();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_reg_step1_invalid_1280.png`,
      fullPage: true,
    });

    await page.locator("#wiz-name").fill("12345");
    await expect(page.getByText("Patient names cannot contain only numbers.")).toBeVisible();

    // Correct name -> error clears
    await page.locator("#wiz-name").fill("Pre604 Unified Patient");
    await expect(page.getByText("Patient names cannot contain only numbers.")).toHaveCount(0);

    // Check mobile stacking on Step 1
    await page.setViewportSize({ width: 390, height: 844 });
    const overflowStep1 = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2
    );
    expect(overflowStep1).toBe(false);
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_reg_step1_mobile_390.png`,
      fullPage: true,
    });

    // Back to 1280x800 and proceed to Step 2
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    await expect(page.getByText("Step 2: Clinical Information")).toBeVisible();

    // B02 & B06: No "(Optional)", no "* (Required)", no persistent range labels
    await expect(page.getByText("(Optional)")).toHaveCount(0);
    await expect(page.getByText("* (Required)")).toHaveCount(0);
    await expect(page.getByText("0.05–30")).toHaveCount(0);

    // B04: Equal 2-column alignment on clinical measurements
    const creatBox = await page.locator("#wiz-obs-serum_creatinine").boundingBox();
    const egfrBox = await page.locator("#wiz-obs-egfr").boundingBox();
    expect(creatBox).not.toBeNull();
    expect(egfrBox).not.toBeNull();
    expect(Math.abs((creatBox?.width ?? 0) - (egfrBox?.width ?? 0))).toBeLessThan(8);

    // B07 & B08: Invalid input & unit-change validation consistency
    await page.locator("#wiz-obs-serum_creatinine").fill("50");
    await expect(page.locator("#wiz-obs-err-serum_creatinine")).toContainText("mg/dL");
    await page.getByLabel("Unit for Serum Creatinine").selectOption("µmol/L");
    await expect(page.locator("#wiz-obs-err-serum_creatinine")).toContainText("µmol/L");
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_reg_step2_unit_err_1280.png`,
      fullPage: true,
    });

    // Correct back to valid value in umol/L (88.4 umol/L = 1.0 mg/dL)
    await page.locator("#wiz-obs-serum_creatinine").fill("88.4");
    await expect(page.locator("#wiz-obs-err-serum_creatinine")).toHaveCount(0);
    await page.locator("#wiz-obs-systolic_bp").fill("126");
    await page.locator("#wiz-obs-diastolic_bp").fill("80");

    // Complete registration
    await page.getByRole("button", { name: "Continue to Review" }).click();
    await page.getByRole("button", { name: "Register Patient" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);

    // B16: Patient Assessment Readiness panel visible & clean Patient Profile title
    await expect(page.getByRole("heading", { name: "Patient Profile", exact: true })).toBeVisible();
    await expect(page.getByText("Patient Assessment Readiness")).toBeVisible();
    await expect(page.getByText("Prediction eligibility has not yet been established.")).toBeVisible();

    // B10, B12, B13: Record Clinical Observations modal shows Previous value WITHOUT auto-filling
    await page.getByRole("button", { name: "Record Observations" }).click();
    await expect(page.getByRole("dialog", { name: "Record Clinical Observations" })).toBeVisible();
    await expect(page.getByText(/Previous: 88\.4 (u|µ)mol\/L/)).toBeVisible();
    await expect(page.locator("#bulk-obs-serum_creatinine")).toHaveValue("");
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_obs_modal_prev_ref_1280.png`,
    });

    // Verify tablet (768x1024) and mobile (360x800) zero horizontal overflow
    await page.setViewportSize({ width: 768, height: 1024 });
    const overflow768 = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2
    );
    expect(overflow768).toBe(false);
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_obs_modal_tablet_768.png`,
    });

    await page.setViewportSize({ width: 360, height: 800 });
    const overflow360 = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2
    );
    expect(overflow360).toBe(false);
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_obs_modal_mobile_360.png`,
    });

    // Close modal & check 1440x900 and 1024x768 on Patient Profile / Readiness Panel
    await page.getByRole("button", { name: "Close dialog" }).click();
    for (const vp of [
      { width: 1440, height: 900 },
      { width: 1024, height: 768 },
    ]) {
      await page.setViewportSize(vp);
      const ov = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2
      );
      expect(ov).toBe(false);
    }

    // Health Trends single-observation state
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("link", { name: "Review Clinical History" }).click();
    await expect(page).toHaveURL(/\/staff\/trends\?patientId=.+/);
    await expect(
      page.getByText("Only one recorded measurement is available for this parameter.")
    ).toBeVisible();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_004_health_trends_single_1280.png`,
      fullPage: true,
    });
  });
});
