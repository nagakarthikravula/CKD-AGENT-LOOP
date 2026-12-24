import crypto from "node:crypto";
import { expect, test } from "@playwright/test";

const adminEmail = process.env.PW_ADMIN_EMAIL ?? "";
const adminPassword = process.env.PW_ADMIN_PASSWORD ?? "";
const staffEmail = `pw.staff.${crypto.randomBytes(3).toString("hex")}@hospital.org`;
const staffPassword = `Stf!${crypto.randomBytes(8).toString("hex")}`;
const rejectedEmail = `pw.reject.${crypto.randomBytes(3).toString("hex")}@hospital.org`;
const rejectedPassword = `Rej!${crypto.randomBytes(8).toString("hex")}`;

test.describe("Jatayuu CKD Package 2 Browser Workflows", () => {
  test("login validation, registration, pending denial, admin approval, staff RBAC, logout, and responsive layout", async ({
    page,
  }) => {
    // 1. Unauthenticated root redirects to /login; verify validation.
    await page.goto("/");
    await expect(page).toHaveURL(/\/login$/);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByRole("alert")).toContainText("valid email address");

    // 2. Staff registration -> pending approval screen.
    await page.getByRole("link", { name: "Register as Staff" }).click();
    await expect(page).toHaveURL(/\/register$/);
    await page.getByLabel("Full Name").fill("PW Synthetic Staff");
    await page.getByLabel("Official Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByLabel("Confirm Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Register (Request Access)" }).click();

    await expect(page).toHaveURL(/\/registration-status$/);
    await expect(page.getByText("Pending Administrator Approval")).toBeVisible();

    // 3. Pending staff denied authentication.
    await page.getByRole("link", { name: "Return to Sign In" }).click();
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByRole("alert")).toContainText("pending administrator approval");

    // 4. Administrator login & dashboard.
    await page.getByLabel("Email Address").fill(adminEmail);
    await page.getByLabel("Password", { exact: true }).fill(adminPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/admin\/dashboard$/);
    await expect(page.getByText("Pending Requests")).toBeVisible();

    // 5. Staff approval via Staff Requests page.
    await page.getByRole("link", { name: "Staff Requests" }).click();
    await expect(page).toHaveURL(/\/admin\/staff\/requests$/);
    await expect(page.getByRole("link", { name: "Staff Requests" })).toHaveClass(/active/);
    await expect(page.getByRole("link", { name: "Staff Management" })).not.toHaveClass(/active/);
    const row = page.locator("tr", { hasText: staffEmail });
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "Approve" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
    await expect(page.getByRole("status")).toContainText("Approved");

    // Admin logout.
    await page.getByRole("button", { name: "Sign Out" }).click();
    await expect(page).toHaveURL(/\/login$/);

    // 6. Approved clinical staff login & RBAC guard.
    await page.getByLabel("Email Address").fill(staffEmail);
    await page.getByLabel("Password", { exact: true }).fill(staffPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/staff\/dashboard$/);
    await expect(
      page.getByText(/Good (morning|afternoon|evening), PW Synthetic Staff/)
    ).toBeVisible();

    // Unauthorized admin route redirects back to /staff/dashboard.
    await page.goto("/admin/dashboard");
    await expect(page).toHaveURL(/\/staff\/dashboard$/);

    // Desktop & Mobile responsive rendering check.
    await page.setViewportSize({ width: 1280, height: 800 });
    const desktopOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth
    );
    expect(desktopOverflow).toBe(false);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("button", { name: "Open navigation" }).click();

    // Logout from mobile drawer removes access.
    await page.getByRole("button", { name: "Sign Out" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await page.goto("/staff/dashboard");
    await expect(page).toHaveURL(/\/login$/);
  });

  test("backend failure state displays unavailable notice", async ({ page }) => {
    await page.route("**/api/v1/auth/me", (route) => route.abort());
    await page.goto("/staff/dashboard");
    await expect(page.getByText("Backend service unavailable")).toBeVisible();
  });

  test("administrator can reject a staff access request and rejected user is denied sign-in", async ({
    page,
  }) => {
    // Register second synthetic staff user.
    await page.goto("/register");
    await page.getByLabel("Full Name").fill("PW Rejected Staff");
    await page.getByLabel("Official Email Address").fill(rejectedEmail);
    await page.getByLabel("Password", { exact: true }).fill(rejectedPassword);
    await page.getByLabel("Confirm Password", { exact: true }).fill(rejectedPassword);
    await page.getByRole("button", { name: "Register (Request Access)" }).click();
    await expect(page).toHaveURL(/\/registration-status$/);

    // Admin signs in and rejects the request with a reason.
    await page.getByRole("link", { name: "Return to Sign In" }).click();
    await page.getByLabel("Email Address").fill(adminEmail);
    await page.getByLabel("Password", { exact: true }).fill(adminPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL(/\/admin\/dashboard$/);

    await page.getByRole("link", { name: "Staff Requests" }).click();
    const row = page.locator("tr", { hasText: rejectedEmail });
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "Reject" }).click();
    await page.getByRole("dialog").getByLabel("Rejection Reason (optional)").fill("Incomplete synthetic verification");
    await page.getByRole("dialog").getByRole("button", { name: "Reject" }).click();
    await expect(page.getByRole("status")).toContainText("Rejected");

    await page.getByRole("button", { name: "Sign Out" }).click();

    // Rejected user is denied sign-in.
    await page.getByLabel("Email Address").fill(rejectedEmail);
    await page.getByLabel("Password", { exact: true }).fill(rejectedPassword);
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByRole("alert")).toContainText("not approved");
  });
});
