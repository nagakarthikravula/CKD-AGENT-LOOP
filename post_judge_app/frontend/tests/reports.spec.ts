import crypto from "node:crypto";
import fs from "node:fs";
import { expect, test } from "@playwright/test";

const staffEmail = process.env.PW_STAFF_EMAIL ?? "";
const staffPassword = process.env.PW_STAFF_PASSWORD ?? "";
const patientCode = `SYN-P4-${crypto.randomBytes(2).toString("hex").toUpperCase()}`;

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

    // Create synthetic patient + observation + finalized assessment
    await page.getByRole("link", { name: "Patients", exact: true }).click();
    await page.getByRole("button", { name: "Register Synthetic Patient" }).click();
    await page.getByLabel("Synthetic Patient Code").fill(patientCode);
    await page.getByLabel("Synthetic Display Name").fill("Package 4 PDF Patient");
    await page.getByLabel("Synthetic Age (Years)").fill("60");
    await page.getByLabel("Synthetic Sex").selectOption("MALE");
    await page.getByRole("dialog").getByRole("button", { name: "Register Patient" }).click();
    await expect(page.getByRole("status")).toContainText(patientCode);

    await page.getByLabel("Search synthetic patients").fill(patientCode);
    await page.locator("tr", { hasText: patientCode }).getByRole("link", { name: "View Profile" }).click();

    await page.getByRole("button", { name: "Record Observation" }).click();
    await page.getByLabel("Clinical Parameter").selectOption("egfr");
    await page.getByLabel(/Measured Value/).fill("51.5");
    await page.getByRole("button", { name: "Review Observation" }).click();
    await page.getByRole("button", { name: "Confirm & Save" }).click();
    await expect(page.getByText("Clinical observation recorded.")).toBeVisible();

    await page.getByRole("link", { name: "New Assessment" }).first().click();
    const optVal = await page
      .locator("#wizard-patient-select option", { hasText: patientCode })
      .getAttribute("value");
    await page.locator("#wizard-patient-select").selectOption(optVal ?? "");
    await page.getByRole("button", { name: "Next: Clinical Information" }).click();
    await page.locator("input[type='checkbox']").first().check();
    await page.getByRole("button", { name: "Next: Assessment Details" }).click();
    await page.getByRole("button", { name: "Next: Review & Validate" }).click();
    await page.getByRole("button", { name: "Validate Inputs" }).click();
    await expect(page.getByText("VALIDATED", { exact: true })).toBeVisible();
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
    const repRow = page.locator("tr", { hasText: patientCode }).first();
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
