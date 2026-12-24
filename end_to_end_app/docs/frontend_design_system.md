# Frontend Design System (`APP-A05`)

## Visual Theme & Architecture

The frontend uses a custom Sage Green CSS design system (`frontend/src/styles/design-system.css`) aligned with the Jatayuu – CKD UI reference rather than adding a separate Tailwind build step:

- Primary Forest Green: `#0F4D3A`
- Accent Emerald: `#2F7D62`
- Light Sage: `#E6F4EC` / `#E1EFE5`
- Background: `#F6FBF7`
- Surface: `#FFFFFF`

## Layouts & Routing

- **`AuthLayout`**: Centered card layout for `/login`, `/register`, and `/registration-status`.
- **`AppShellLayout`**: Responsive dark-green sidebar + top bar + persistent synthetic-data research-prototype footer.
- **Role-Protected Routing**: `ProtectedRoute` enforces `ADMIN` vs `CLINICAL_STAFF` routes on the client, backed by server-side authorization on every API call.
- **Pending Clinical Modules**: `/staff/patients`, `/staff/assessments/new`, `/staff/assessments`, `/staff/trends`, `/staff/worklist`, `/staff/analytics`, and `/staff/reports` render explicit pending-implementation shells without fabricated clinical metrics.
