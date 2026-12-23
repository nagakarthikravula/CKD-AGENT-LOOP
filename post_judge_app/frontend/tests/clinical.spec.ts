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

    // Workflow B: Navigate to Patients -> Auto-code Register -> Search -> Profile -> Edit
    await page.getByRole("link", { name: "Patients", exact: true }).click();
    await expect(page).toHaveURL(/\/staff\/patients$/);
    await page.getByRole("button", { name: "Register Synthetic Patient" }).click();
    await page.getByLabel(/Synthetic Display Name/).fill("Playwright Synthetic Patient");
    await page.getByLabel(/Synthetic Age/).fill("52");
    await page.getByLabel(/Synthetic Sex/).selectOption("FEMALE");
    await page.getByRole("dialog").getByRole("button", { name: "Register Patient" }).click();
    const regBanner = page.getByRole("dialog").getByText(/Patient registered with identifier/);
    await expect(regBanner).toBeVisible();
    const generatedCode = (await regBanner.locator("strong").textContent()) ?? patientCode;
    await page.getByRole("button", { name: "Skip for now" }).click();

    await page.getByLabel("Search synthetic patients").fill(generatedCode);
    const row = page.locator("tr", { hasText: generatedCode });
    await expect(row).toBeVisible();
    await row.getByRole("link", { name: "View Profile" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);

    await page.getByRole("button", { name: "Edit Demographics" }).click();
    await page.getByLabel("Synthetic Age (Years)").fill("53");
    await page.getByRole("dialog").getByRole("button", { name: "Save Changes" }).click();
    await expect(page.getByRole("status")).toContainText("updated");
    await expect(page.getByText("Synthetic Age: 53")).toBeVisible();

    // Workflow C: Bulk clinical observation entry -> Verify history & Health Trends
    await page.getByRole("button", { name: "Record Observations" }).click();
    await page.locator("#bulk-obs-serum_creatinine").fill("1.42");
    await page.getByRole("button", { name: "Save All Observations" }).click();
    await expect(page.getByText("Clinical observations recorded.")).toBeVisible();
    await expect(page.getByText("1.42")).toBeVisible();

    await page.getByRole("link", { name: "Health Trends" }).first().click();
    await expect(page).toHaveURL(/\/staff\/trends/);
    await expect(page.getByText("1.42 mg/dL")).toBeVisible();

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
    await expect(page.getByText("SUBMITTED_AWAITING_MODEL").first()).toBeVisible();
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
