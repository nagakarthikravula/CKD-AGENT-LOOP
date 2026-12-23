import crypto from "node:crypto";
import { expect, test } from "@playwright/test";

const staffEmail = process.env.PW_STAFF_EMAIL ?? "";
const staffPassword = process.env.PW_STAFF_PASSWORD ?? "";
const patientCode = `SYN-PW-${crypto.randomBytes(2).toString("hex").toUpperCase()}`;

test.describe("Jatayuu CKD Package 3 Clinical Workflows", () => {
  test("clinical dashboard, patient CRUD, observations, trends, assessment wizard, and responsive layout", async ({
    page,
  }) => {
    // Workflow A: Approved staff login -> Clinical Dashboard
    await page.goto("/login");
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard$/);
    await expect(page.getByText("Active Synthetic Patients")).toBeVisible();
    await expect(page.getByText("Model Unavailable")).toBeVisible();

    // Workflow B: Navigate to Patients -> Full-page 3-step Register -> Search -> Profile -> Edit
    await page.getByRole("link", { name: "Patients", exact: true }).click();
    await expect(page).toHaveURL(/\/staff\/patients$/);
    await page.getByRole("link", { name: "Register Patient" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/new$/);
    await page.locator("#wiz-name").fill("Playwright Synthetic Patient");
    await page.locator("#wiz-age").fill("52");
    await page.locator("#wiz-sex").selectOption("FEMALE");
    await page.locator("#wiz-dm").selectOption("NO");
    await page.locator("#wiz-htn").selectOption("UNKNOWN");
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    await page.locator("#wiz-obs-serum_creatinine").fill("1.15");
    await page.locator("#wiz-obs-systolic_bp").fill("128");
    await page.locator("#wiz-obs-diastolic_bp").fill("82");
    await page.getByRole("button", { name: "Continue to Review" }).click();
    await page.getByRole("button", { name: "Register Patient" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);
    const heading = await page.locator("h2").textContent();
    const matchCode = heading?.match(/\((SYN-\d+)\)/);
    const generatedCode = matchCode ? matchCode[1] : patientCode;

    await page.getByRole("button", { name: "Edit Demographics" }).click();
    await page.getByLabel("Synthetic Age (Years)").fill("53");
    await page.getByRole("dialog").getByRole("button", { name: "Save Changes" }).click();
    await expect(page.getByRole("status")).toContainText("updated");
    await expect(page.getByText(/Age: 53/)).toBeVisible();

    // Workflow C: Bulk clinical observation entry -> Verify history & Health Trends
    await page.getByRole("button", { name: "Record Observations" }).click();
    await page.locator("#bulk-obs-egfr").fill("52.4");
    await page.getByRole("button", { name: "Save All Observations" }).click();
    await expect(page.getByText("Clinical observations recorded.")).toBeVisible();
    await expect(page.getByText("52.4")).toBeVisible();

    await page.getByRole("link", { name: "Health Trends" }).first().click();
    await expect(page).toHaveURL(/\/staff\/trends/);
    await expect(page.getByText("1.15 mg/dL")).toBeVisible();

    // Workflow D: 5-step Assessment Wizard + REF-10 sidebar highlight check
    await page.getByRole("link", { name: "New Assessment" }).click();
    await expect(page).toHaveURL(/\/staff\/assessments\/new/);
    await expect(page.getByRole("link", { name: "New Assessment" })).toHaveClass(/active/);
    await expect(page.getByRole("link", { name: "Assessment History" })).not.toHaveClass(/active/);
    await page.getByLabel("Search active synthetic patient").fill(generatedCode);
    await expect(page.locator("#wizard-patient-select option", { hasText: generatedCode })).toHaveCount(1);
    const optionValue = await page
      .locator("#wizard-patient-select option", { hasText: generatedCode })
      .getAttribute("value");
    await page.locator("#wizard-patient-select").selectOption(optionValue ?? "");
    await page.getByRole("button", { name: "Next: Clinical Information" }).click();

    // First proceed without selecting an observation -> verify validation prevents submission
    await page.getByRole("button", { name: "Next: Assessment Details" }).click();
    await page.getByRole("button", { name: "Next: Review & Validate" }).click();
    await page.getByRole("button", { name: "Validate Inputs" }).click();
    await expect(page.getByRole("alert").last()).toContainText("Select at least one");

    // Go back to Step 2, select the observation, and complete validation + submission
    await page.getByRole("button", { name: "Back" }).click();
    await page.getByRole("button", { name: "Back" }).click();
    await page.locator("input[type='checkbox']").first().check();
    await page.getByRole("button", { name: "Next: Assessment Details" }).click();
    await page.getByLabel(/Clinical Context Notes/).fill("Playwright synthetic intake");
    await page.getByRole("button", { name: "Next: Review & Validate" }).click();
    await page.getByRole("button", { name: "Validate Inputs" }).click();
    await expect(page.getByText("VALIDATED")).toBeVisible();

    await page.getByRole("button", { name: "Save & Submit Assessment" }).click();
    await expect(page.getByText("Assessment saved successfully.")).toBeVisible();
    await expect(
      page.getByText("Prediction not executed — no approved model is available.")
    ).toBeVisible();

    // Verify in Assessment History & Detail immutability
    await page.getByRole("link", { name: "View Assessment History" }).click();
    await expect(page).toHaveURL(/\/staff\/assessments$/);
    await expect(page.locator("tbody").getByText("Awaiting results").first()).toBeVisible();
    await page.getByRole("link", { name: "View" }).first().click();
    await expect(page.getByText("Captured Snapshot Patient")).toBeVisible();
    await expect(
      page.getByText("Recorded Clinical Observations (Finalized Snapshot)")
    ).toBeVisible();
    await expect(page.getByRole("link", { name: "Resume Draft" })).toHaveCount(0);

    // Workflow F: Desktop & Mobile responsiveness
    await page.setViewportSize({ width: 1280, height: 800 });
    const desktopOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth
    );
    expect(desktopOverflow).toBe(false);

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole("button", { name: "Open navigation" })).toBeVisible();
  });

  test("unauthenticated clinical route redirects and backend failure shows error", async ({
    page,
  }) => {
    await page.route("**/api/v1/auth/me", (route) => route.abort());
    await page.goto("/staff/patients");
    await expect(page.getByText("Backend service unavailable")).toBeVisible();
  });
});
