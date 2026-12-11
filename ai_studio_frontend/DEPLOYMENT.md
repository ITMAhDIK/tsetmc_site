# GitHub Pages deployment

This is the Google AI Studio React + TypeScript frontend, with the API integration fixes documented in `API_INTEGRATION_MAP.md` and `INTEGRATION_VALIDATION.md`.

The production Pages workflow builds this directory from the `main` branch and deploys the generated `dist/` artifact to the existing `tloomberg.ir` Pages domain. The source project remains isolated from the Python and service code at the repository root.

## Preview the interface

Open the site with `?preview=1` to explicitly enable deterministic demo fixtures. Demo data is not live market data and does not replace the production APIs.

## API origins

The workflow accepts these optional GitHub Actions repository variables:

- `VITE_API_BASE`: Market API HTTPS origin.
- `VITE_AUTH_API_BASE`: SaaS/Identity API HTTPS origin.
- `VITE_WORKSPACE_API_BASE`: Workspace API HTTPS origin (usually the SaaS origin).

Without those values, the browser client uses same-origin relative API paths. GitHub Pages itself does not proxy backend requests; configure the API origins and backend CORS/cookie policy before expecting live data, login, or Workspace features.

The build also copies `index.html` to `404.html` so BrowserRouter deep links resolve on GitHub Pages.
