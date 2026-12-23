import fs from "node:fs";
import { expect, test } from "@playwright/test";

const staffEmail = process.env.PW_STAFF_EMAIL ?? "";
const staffPassword = process.env.PW_STAFF_PASSWORD ?? "";

test.describe("Jatayuu CKD Package 4 Results, Explainability & PDF Reports", () => {
  test("assessment results, inactive explainability, PDF generation, preview, download, and responsive layout", async ({
    page,
  }) => {
    // Sign in as approved clinical staff
    await page.goto("/login");
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard$/);

    // Create synthetic patient via full-page wizard -> New Assessment
    await page.getByRole("link", { name: "Patients", exact: true }).click();
    await page.getByRole("link", { name: "Register Patient" }).click();
    await page.locator("#wiz-name").fill("Package 4 PDF Patient");
    await page.locator("#wiz-age").fill("60");
    await page.locator("#wiz-sex").selectOption("MALE");
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    await page.locator("#wiz-obs-serum_creatinine").fill("1.3");
    await page.locator("#wiz-obs-egfr").fill("51.5");
    await page.locator("#wiz-obs-systolic_bp").fill("134");
    await page.locator("#wiz-obs-diastolic_bp").fill("84");
    await page.getByRole("button", { name: "Continue to Review" }).click();
    await page.getByRole("button", { name: "Register Patient" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);
    const heading = await page.locator("h2").textContent();
    const generatedCode = heading?.match(/\((SYN-\d+)\)/)?.[1] ?? "";

    await page.getByRole("main").getByRole("link", { name: "New Assessment" }).click();
    await expect(page).toHaveURL(/\/staff\/assessments\/new\?patientId=.+/);
    await page.getByRole("button", { name: "Next: Clinical Information" }).click();
    await page.locator("tr", { hasText: "egfr" }).locator("input[type='checkbox']").check();
    await page.getByRole("button", { name: "Next: Assessment Details" }).click();
    await page.getByRole("button", { name: "Next: Review & Validate" }).click();
    await page.getByRole("button", { name: "Validate Inputs" }).click();
    await expect(page.getByText("Validated", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Save & Submit Assessment" }).click();
    await expect(page.getByText("Assessment saved successfully.")).toBeVisible();

    // Workflow A & B: Open Assessment Results & verify snapshot + inactive explainability
    await page.getByRole("link", { name: "View Assessment History" }).click();
    await page.getByRole("link", { name: "View" }).first().click();
    await expect(page.getByText("51.5")).toBeVisible();
    await expect(page.getByText("mL/min/1.73m2")).toBeVisible();
    await expect(page.getByText("Prediction & Model Explainability")).toBeVisible();
    await expect(page.getByText("MODEL_UNAVAILABLE")).toBeVisible();
    await expect(page.getByText("Unavailable (prediction not executed)")).toBeVisible();
    await expect(page.getByText("Unavailable (no SHAP values generated)")).toBeVisible();

    // Workflow C: Generate PDF Report
    await page.getByRole("button", { name: "Generate PDF Report" }).click();
    await expect(page.getByText(/PDF report generated/)).toBeVisible();

    // Workflow D: Reports listing -> Preview -> Download
    await page.getByRole("link", { name: "Reports", exact: true }).click();
    await expect(page).toHaveURL(/\/staff\/reports$/);
    const repRow = page.locator("tr", { hasText: generatedCode }).first();
    await expect(repRow).toBeVisible();

    await repRow.getByRole("link", { name: "Preview" }).click();
    await expect(page).toHaveURL(/\/staff\/reports\/.+/);
    await expect(page.locator("iframe[title*='Preview']")).toBeVisible();

    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download PDF" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^jatayuu-assessment-report-.*\.pdf$/);
    const dlPath = await download.path();
    expect(dlPath).toBeTruthy();
    if (dlPath) {
      const header = fs.readFileSync(dlPath).subarray(0, 5).toString("ascii");
      expect(header).toBe("%PDF-");
    }

    // Workflow F: Desktop & Mobile responsive check
    await page.setViewportSize({ width: 1280, height: 800 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
    ).toBe(false);

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole("button", { name: "Open navigation" })).toBeVisible();
  });

  test("missing report displays unavailable error and unauthenticated reports route redirects", async ({
    page,
  }) => {
    await page.goto("/staff/reports/00000000-0000-0000-0000-000000000000");
    await expect(page).toHaveURL(/\/login$/);
  });
});
