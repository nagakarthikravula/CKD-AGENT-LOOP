import { expect, test } from "@playwright/test";

const staffEmail = process.env.PW_STAFF_EMAIL ?? "";
const staffPassword = process.env.PW_STAFF_PASSWORD ?? "";
const adminEmail = process.env.PW_ADMIN_EMAIL ?? "";
const adminPassword = process.env.PW_ADMIN_PASSWORD ?? "";
const shotDir = process.env.P5_SCREENSHOT_DIR ?? "";

test.describe("Jatayuu CKD REF2 Usability, Activity & Retention Workflows", () => {
  test("incomplete registration resume, patient status controls, assessment clear/archive, about responsive, and admin retention", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/login");
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard$/);

    // 1. Full-page wizard: Save incomplete registration -> Resume -> Complete
    await page.getByRole("link", { name: "Patients", exact: true }).click();
    await page.getByRole("link", { name: "Register Patient" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/new$/);
    await expect(page.getByText("Patient identifier assigned automatically.")).toBeVisible();

    await page.locator("#wiz-name").fill("Ref2 Incomplete Patient");
    await page.locator("#wiz-age").fill("57");
    await page.locator("#wiz-sex").selectOption("FEMALE");
    await page.locator("#wiz-dm").selectOption("YES");
    await page.locator("#wiz-htn").selectOption("UNKNOWN");
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    if (shotDir) {
      await page.screenshot({ path: `${shotDir}/ref2_desktop_reg.png`, fullPage: false });
    }
    await page.locator("#wiz-obs-serum_creatinine").fill("999");
    await page.getByRole("button", { name: "Continue to Review" }).click();
    await expect(page.getByText(/Cannot continue: Serum Creatinine must be between 0\.05–30 mg\/dL/)).toBeVisible();
    await expect(page.locator("#wiz-obs-err-serum_creatinine")).toBeVisible();
    await page.locator("#wiz-obs-serum_creatinine").fill("1.4");
    await expect(page.locator("#wiz-obs-err-serum_creatinine")).toHaveCount(0);
    await page.getByRole("button", { name: "Continue to Review" }).click();
    await page.getByRole("button", { name: "Save Incomplete Registration" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);
    await expect(page.getByText("Incomplete registration")).toBeVisible();

    await page.getByRole("link", { name: /Resume & Complete Registration/ }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/new\?resume=/);
    await page.getByRole("button", { name: "Continue to Clinical Information" }).click();
    await page.locator("#wiz-obs-systolic_bp").fill("132");
    await page.locator("#wiz-obs-diastolic_bp").fill("84");
    await page.getByRole("button", { name: "Continue to Review" }).click();
    await page.getByRole("button", { name: "Complete Registration" }).click();
    await expect(page).toHaveURL(/\/staff\/patients\/.+/);
    await expect(page.getByText("Incomplete registration")).toHaveCount(0);

    // 2. Manual Mark Inactive -> Filter Inactive -> Reactivate
    await page.getByRole("button", { name: "Mark Inactive" }).click();
    await page.locator("#patient-status-reason").fill("Temporary relocation");
    await page.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText("Inactive", { exact: true })).toBeVisible();

    await page.getByRole("link", { name: "Patients", exact: true }).click();
    await page.getByLabel("Filter patient status").selectOption("inactive");
    await expect(page.getByText("Ref2 Incomplete Patient")).toBeVisible();
    if (shotDir) {
      await page.screenshot({ path: `${shotDir}/ref2_desktop_patients.png`, fullPage: false });
    }
    await page.getByRole("row", { name: /Ref2 Incomplete Patient/ }).getByRole("link", { name: "View Profile" }).click();
    await page.getByRole("button", { name: "Reactivate Patient" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText("Active", { exact: true })).toBeVisible();

    // 3. New Assessment Clear / Change Patient
    await page.getByRole("complementary").getByRole("link", { name: "New Assessment" }).click();
    await expect(page.locator("#wizard-patient-select")).toBeVisible();
    const firstOpt = await page.locator("#wizard-patient-select option").nth(1).getAttribute("value");
    if (firstOpt) {
      await page.locator("#wizard-patient-select").selectOption(firstOpt);
      await page.getByRole("button", { name: "Clear / Change Patient" }).click();
      await expect(page.locator("#wizard-patient-select")).toHaveValue("");
    }

    // 4. Staff About Page responsive check (Desktop 1280x800, Tablet 768x1024, Mobile 390x844)
    await page.getByRole("link", { name: "About" }).click();
    await expect(page.getByText(/three months/)).toBeVisible();
    if (shotDir) {
      await page.screenshot({ path: `${shotDir}/ref2_desktop_about.png`, fullPage: false });
    }
    for (const [w, h, fname] of [
      [768, 1024, "ref2_tablet_about.png"],
      [390, 844, "ref2_mobile_about.png"],
    ] as const) {
      await page.setViewportSize({ width: w, height: h });
      await page.waitForTimeout(250);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 2
      );
      expect(overflow).toBe(false);
      if (shotDir) {
        await page.screenshot({ path: `${shotDir}/${fname}`, fullPage: false });
      }
    }

    // 5. Admin Staff Management & Inactivity Policy
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("button", { name: /Sign out/i }).click();
    await page.getByLabel("Email Address").fill(adminEmail);
    await page.getByLabel("Password", { exact: true }).fill(adminPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/admin\/dashboard$/);

    await page.getByRole("link", { name: "Staff Management" }).click();
    await page.getByLabel("Patient Inactivity Review Period:").selectOption("30");
    await expect(page.getByText(/Updated patient inactivity review period to 30 days/)).toBeVisible();
  });
});
