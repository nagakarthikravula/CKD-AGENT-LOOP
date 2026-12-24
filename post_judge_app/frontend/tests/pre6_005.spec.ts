import { expect, test } from "@playwright/test";

const STAFF_EMAIL = process.env.PW_STAFF_EMAIL!;
const STAFF_PASSWORD = process.env.PW_STAFF_PASSWORD!;
const ADMIN_EMAIL = process.env.PW_ADMIN_EMAIL!;
const ADMIN_PASSWORD = process.env.PW_ADMIN_PASSWORD!;
const ARTIFACT_DIR =
  "C:/Users/ASUS/.gemini/antigravity/brain/594e1682-db4a-4a51-9315-879324a6f8ef";

test.describe("APP-PRE6-005 Published Research Model Integration", () => {
  test("verifies Admin/Staff model separation, approved-model 503 boundary, and live synthetic research prediction", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });

    // 1. Admin Dashboard: clean welcome greeting & simplified System Summary
    await page.goto("/login");
    await page.getByLabel("Email Address").fill(ADMIN_EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(ADMIN_PASSWORD);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/admin\/dashboard/);

    await expect(page).toHaveTitle("Jatayuu-CKD");
    const faviconHref = await page.locator('link[rel="icon"]').getAttribute("href");
    expect(faviconHref).toBe("/favicon.svg");

    await expect(
      page.getByRole("heading", { name: /Good (morning|afternoon|evening), Administrator/ })
    ).toBeVisible();
    await expect(page.getByText("Prediction Service")).toBeVisible();
    await expect(page.getByText("Online")).toBeVisible();

    const approvedRes = await page.request.get("http://127.0.0.1:8015/api/v1/models/approved");
    expect(approvedRes.status()).toBe(503);

    await page.screenshot({
      path: `${ARTIFACT_DIR}/master_tune_admin_dashboard.png`,
      fullPage: true,
    });

    await page.goto("/admin/system-status");
    await expect(page.getByText("Prediction Service")).toBeVisible();
    await expect(page.getByText("Online")).toBeVisible();
    await page.locator("summary").click();
    await expect(page.getByText("simulated_decline_5pct_12m")).toBeVisible();

    await page.screenshot({
      path: `${ARTIFACT_DIR}/master_tune_system_status.png`,
      fullPage: true,
    });

    // Logout admin
    await page.getByRole("button", { name: /Sign out|Logout/i }).click();
    await expect(page).toHaveURL(/\/login/);

    // 2. Staff Dashboard & Assessment Research Inference Workflow
    await page.getByLabel("Email Address").fill(STAFF_EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(STAFF_PASSWORD);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard/);

    await expect(
      page.getByText("Manage patient records, assessments and follow-up activities.")
    ).toBeVisible();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/final29_staff_dashboard.png`,
      fullPage: true,
    });

    // Register a synthetic patient with all required clinical parameters for published-model inference
    await page.goto("/staff/patients/new");
    await expect(page).toHaveURL(/\/staff\/patients\/new/);
    await page.locator("#wiz-name").fill("Pre605 Research Patient");
    await page.locator("#wiz-age").fill("76");
    await page.getByLabel(/Sex/i).selectOption("FEMALE");
    await page.getByLabel(/Diabetes/i).selectOption("YES");
    await page.getByLabel(/Hypertension/i).selectOption("YES");
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    await expect(page.getByText("Step 2: Clinical Information")).toBeVisible();

    await page.getByRole("spinbutton", { name: "Serum Creatinine" }).fill("1.05");
    await page.getByRole("spinbutton", { name: "Blood Urea Nitrogen (BUN)" }).fill("16.3");
    await page.getByRole("spinbutton", { name: "Uric Acid" }).fill("6.1");
    await page.getByRole("spinbutton", { name: "Serum Albumin" }).fill("3.4");
    await page.getByRole("spinbutton", { name: /BMI/i }).fill("28.5");
    await page.getByRole("spinbutton", { name: "HbA1c" }).fill("7.4");
    await page.getByRole("spinbutton", { name: "Blood Glucose" }).fill("150");
    await page.getByRole("spinbutton", { name: "Serum Potassium" }).fill("4.5");
    await page.getByRole("spinbutton", { name: "Serum Sodium" }).fill("139");
    await page.getByRole("spinbutton", { name: /Systolic/i }).fill("134");
    await page.getByRole("spinbutton", { name: /Diastolic/i }).fill("79");
    await page.getByRole("spinbutton", { name: /UACR/i }).fill("135");

    await page.getByRole("button", { name: "Continue to Review" }).click();
    await page.getByRole("button", { name: "Register Patient" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);

    // Run Assessment from New Assessment
    await page.getByRole("link", { name: "New Assessment" }).first().click();
    await expect(page).toHaveURL(/\/staff\/assessments\/new/);
    await page.getByLabel("Search Patient by ID or Name").fill("Pre605 Research Patient");
    const patientSelect = page.getByLabel("Active Patient");
    const targetOption = await patientSelect
      .locator("option", { hasText: "Pre605 Research Patient" })
      .first()
      .getAttribute("value");
    expect(targetOption).toBeTruthy();
    await patientSelect.selectOption(targetOption!);

    await page.getByRole("button", { name: "Validate Inputs" }).click();
    await expect(page.getByText("Validated", { exact: true })).toBeVisible();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/final31_new_assessment.png`,
      fullPage: true,
    });
    await page.getByRole("button", { name: "Generate Assessment Result" }).click();
    await expect(page.getByText("Assessment Completed")).toBeVisible();
    await expect(page.getByText("Kidney Function Decline Prediction")).toBeVisible();
    await expect(page.getByTestId("prediction-score-percent")).toContainText("%");
    await expect(page.getByText(/Low Risk|Moderate Risk|High Risk/).first()).toBeVisible();
    await expect(page.getByText("Logistic Regression Estimate")).toHaveCount(0);

    await page.screenshot({
      path: `${ARTIFACT_DIR}/final_auto_prediction_result.png`,
      fullPage: true,
    });

    await page.getByRole("link", { name: "View Full Results" }).click();
    await expect(page).toHaveURL(/\/staff\/assessments\/.+/);

    // Single primary prediction card + accessible progressbar
    await expect(page.getByText("Kidney Function Decline Prediction")).toBeVisible();
    await expect(page.getByRole("progressbar")).toBeVisible();
    await expect(page.getByTestId("prediction-score-percent")).toContainText("%");
    await expect(page.getByText("Logistic Regression Estimate")).toHaveCount(0);

    // Persistence across browser reload
    await page.reload();
    await expect(page.getByText("Kidney Function Decline Prediction")).toBeVisible();
    await expect(page.getByTestId("prediction-score-percent")).toContainText("%");
    await page.screenshot({
      path: `${ARTIFACT_DIR}/final32_assessment_results.png`,
      fullPage: true,
    });

    // Generate PDF report containing single primary score & risk category
    await page.getByRole("button", { name: "Generate PDF Report" }).click();
    await expect(page.getByText(/PDF report generated/)).toBeVisible();

    // Assessment History displays "Completed" and single score + risk category
    await page.getByRole("link", { name: "Assessment History" }).last().click();
    await expect(page).toHaveURL(/\/staff\/assessments$/);
    await expect(page.getByText("Completed", { exact: true }).first()).toBeVisible();
    await expect(page.getByText(/% · (Low|Moderate|High) Risk/).first()).toBeVisible();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/final33_assessment_history.png`,
      fullPage: true,
    });

    await page.screenshot({
      path: `${ARTIFACT_DIR}/pre6_005_assessment_research_predict.png`,
      fullPage: true,
    });

    // TUNE-147: Staff Dashboard Recent Assessments shows Completed + score + risk category
    await page.goto("/staff/dashboard");
    await expect(page.getByText("Recent Assessments")).toBeVisible();
    await expect(page.getByText("Completed", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Pre605 Research Patient").first()).toBeVisible();
    await expect(page.getByText("SUBMITTED_AWAITING_MODEL")).toHaveCount(0);
    await expect(page.getByText("NOT_EXECUTED")).toHaveCount(0);
    await page.screenshot({
      path: `${ARTIFACT_DIR}/tune147_staff_dashboard.png`,
      fullPage: true,
    });

    // FINAL-27 Profile & Settings layout check (equal cards, password visibility toggle)
    await page.goto("/staff/profile");
    await expect(page.getByRole("heading", { name: "Account Information" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Show Passwords" })).toBeVisible();
    await page.screenshot({
      path: `${ARTIFACT_DIR}/final_master_profile_settings.png`,
      fullPage: true,
    });
  });
});
