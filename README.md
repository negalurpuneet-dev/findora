# Findora

Findora is a Django local service finder for discovering nearby professionals and managing service requests. The application uses PostgreSQL, Django's built-in authentication, server-rendered HTML, local CSS, and lightweight vanilla JavaScript.

The project prompt attachment mentions a separate project specification PDF, but no PDF was present in the project. The categories currently suggested by the prompt are starter catalog entries; update them in Django admin to match the approved specification.

## Features

- Customer and provider registration, login, and role-aware dashboards.
- Provider signup records a service category, skills, city/town, locality, and experience in the existing profile models.
- Admin-managed service categories and verified provider profiles.
- Search by provider/service, category, locality, experience, availability, and rating.
- Listing details and booking requests with preferred date, time, and location.
- Provider accept/reject, start, and completion workflow; customer cancellation.
- Database notifications, completed-booking reviews, and support complaints.
- Private, responsive Findora administration panel with real PostgreSQL-backed metrics and role-scoped management pages.
- Provider verification, category and listing management, customer accounts, booking workflow, review moderation, complaints, employee permissions, and read-only admin audit history.
- Responsive pages with local styles and no required third-party APIs.
- Responsive navigation, accessible search controls, provider management, and real-data dashboard summaries.

The frontend lives in `templates/core/`, `static/core/site.css`, and `static/core/site.js`; the hero illustration is a locally bundled SVG. Django searches the project `static/` directory via `STATICFILES_DIRS`. This setting is necessary for `runserver` to find the stylesheet and script; without it, page templates still render but asset requests return 404.

## Requirements

- Python 3.12 or later.
- PostgreSQL (the default database is `findora_db`).
- Django, Pillow, and a PostgreSQL driver, available in the Python environment.

No external maps, AI, payment, or SMS credentials are needed for core functionality. Email uses Django's console backend by default; configure SMTP credentials through environment variables for real password-reset delivery. Maps and payments are not implemented.

## Local setup

1. Create and activate a virtual environment if needed.
2. Install the project dependencies with `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env`, then set `DJANGO_SECRET_KEY` and `LOCAL_DB_PASSWORD` for your local PostgreSQL installation. `DB_PASSWORD` is only for the Neon connection. The settings loader reads `.env` and `.env.local`; both are excluded from Git.
4. Confirm PostgreSQL is running and that the configured user can access the existing `findora_db`. The application does not create, drop, or reset that database.
5. From the project directory, run:

   ```powershell
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver
   ```

6. Open <http://127.0.0.1:8000/> for the public website. The private staff sign-in is <http://127.0.0.1:8000/staff/login/>; the advanced Django admin is at <http://127.0.0.1:8000/admin/>.

## Private administration and team access

The public website starts at `/` and renders the home page for both signed-in and signed-out visitors. The administration panel is a separate interface at `/staff/login/` and `/staff/dashboard/`; its links do not appear on customer/provider pages. Unauthenticated `/admin/` requests also redirect to the private staff login. Customers and providers receive a forbidden response if they try to open private administration routes directly.

Create the primary owner account securely with `python manage.py createsuperuser`. Django prompts for the username and password; do not put credentials in source code or a command line. Sign in at `/staff/login/` (or the protected `/admin/`). The owner can open `/staff/team/` to create employee accounts, set initial credentials, assign only the required Findora view/add/change permissions, inspect last-login status, reset passwords, or deactivate accounts. There is no public administrator or employee registration. Employees are not superusers, cannot manage User or Group records, and must change their initial/reset password before accessing the panel. Passwords are stored using Django's configured hashers and never appear in the management interface.

Grant the dashboard permission separately from model permissions: analytics display database aggregates, while pages containing identifiable customer/provider/booking/review/complaint records require their corresponding model view permissions. Editing actions require the matching change/add permission. Only the primary superuser can manage employee accounts and activate/deactivate customer/provider accounts. Use a unique temporary password and provide it privately. To revoke access immediately, deactivate the employee from `/staff/team/`.

The admin dashboard includes live account, provider verification, catalog, booking, review, complaint, and active employee counts; 14-day booking activity; booking-state distribution; popular categories; and permission-gated recent queues. Dedicated pages provide search, filters, pagination, and empty states for categories, listings, providers, customers, bookings, reviews, and complaints. Booking state changes follow the existing allowed workflow and create immutable status-history records; administrative changes are recorded in a read-only audit log that never stores passwords.

Migrations `0003`–`0006` add the team-account controls, category icon identifiers, complaint resolution notes, booking status history, and admin audit log. Migration `0009` adds an optional provider-category relationship and seeds the `Other` category without changing existing provider records. Migration `0010` adds an optional profile-picture reference and the staff profile role; existing profile and user records are preserved. Apply migrations with `python manage.py migrate`; do not reset the database.

The initial migration adds the suggested starter categories. Provider profiles are not publicly discoverable until an administrator verifies them. Administrators can edit or deactivate categories to align them with the approved specification.

## Faculty demonstration data

After applying migrations, populate the existing database without resetting it:

```powershell
python manage.py migrate
python manage.py seed_demo_data
```

The command creates or updates 20 demo customers, 12 verified demo providers and profiles, up to 8 missing suggested categories, 12 service listings, 35 bookings, 25 reviews for completed demo bookings, 32 notifications, and 4 complaints. Existing categories with the suggested names are reused and not rewritten. All account passwords are set with Django's password hashing. Demo login usernames are `demo_customer01` through `demo_customer20` and `demo_provider01` through `demo_provider12`; their shared demo-only password is `Findora-Demo-2026!`. Change these credentials or remove the demo accounts before using a publicly accessible deployment. Demo customer/provider accounts are not staff.

Seeded records have an `is_demo` marker and demo accounts use reserved usernames and `example.com` addresses. Phone numbers use fictional 202-555-01xx numbers. Profile photos are saved under the local `media/` directory and are served only to the signed-in owner. Vercel's function filesystem is ephemeral, so local uploads are not durable there. The current booking workflow has no distinct `Scheduled` status: upcoming accepted bookings are displayed as scheduled work, so the seeder uses the existing `Accepted` status for that workflow.

Remove seeded data safely with:

```powershell
python manage.py remove_demo_data
```

Cleanup deletes only records marked as demo, preserves shared/pre-existing categories and all unmarked accounts, and stops before deletion if it finds unmarked records attached to demo accounts, listings, or bookings. The demo marker migration adds nullable-in-practice Boolean ownership flags with a `False` default; existing records are preserved and remain unmarked.

### Phase 3 final-review accounts

For the focused Phase 3 demonstration, apply migrations and run this idempotent command against the local development database:

```powershell
python manage.py migrate
python manage.py seed_phase3_demo
```

It creates three customers, three verified providers (electrician, plumber, and carpenter), one superuser demo administrator, four bookings spanning pending/accepted/in-progress/completed, and a review. Existing categories and records are reused; a reserved username/email collision stops the transaction, and existing account passwords are never changed. The command refuses non-local databases and `DEBUG=False` deployments unless explicitly enabled with `--allow-production` and a unique password is supplied. Do not seed public deployments with shared demonstration credentials.

Demo sign-in uses the regular login at `/login/`; the administrator signs in at `/staff/login/`.

| Role | Username | Password |
| --- | --- | --- |
| Customer | `phase3_demo_customer1` | `Findora-Phase3-Demo!2026` |
| Customer | `phase3_demo_customer2` | `Findora-Phase3-Demo!2026` |
| Customer | `phase3_demo_customer3` | `Findora-Phase3-Demo!2026` |
| Electrician | `phase3_demo_electrician` | `Findora-Phase3-Demo!2026` |
| Plumber | `phase3_demo_plumber` | `Findora-Phase3-Demo!2026` |
| Carpenter | `phase3_demo_carpenter` | `Findora-Phase3-Demo!2026` |
| Administrator | `phase3_demo_admin` | `Findora-Phase3-Demo!2026` |

These are only the initial credentials for newly created demo accounts. The command preserves passwords changed after its first run.

For the second-review account set, use the separate idempotent command:

```powershell
python manage.py seed_findora_demo
```

It creates 10 customer, 10 provider, and 10 non-superuser staff accounts with usernames reserved under `findora_demo_`. Providers receive one service listing each; demo customers receive a completed booking and review so their demo address and provider rating use existing model relationships. `Profile` has no address field, so customer addresses are stored on those demo bookings. Existing records using a reserved username or email cause the command to stop without changing them. The default password is `246810`; override it with `FINDORA_DEMO_PASSWORD` or `--password`. The command writes `findora_demo_credentials.csv` in the project root; that file is excluded from Git because it contains plaintext demo credentials. Staff accounts are tagged with a dedicated marker group and receive only the Findora dashboard plus their assigned model permissions; none is a superuser.

## Testing and checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

The configured database engine is PostgreSQL. Local development uses `DATABASE_TARGET=local` and `LOCAL_DB_*` values in the ignored `.env.local`; the checked-in `.env.example` contains placeholders only. Set `DATABASE_TARGET=neon` to use Neon locally. A `DATABASE_URL` takes precedence when supplied. Vercel and non-debug deployments default to Neon and require `DB_SSLMODE=require`; never put database credentials in source control.

## Faculty workflow demonstration

1. Start PostgreSQL and confirm `.env.local` targets the intended local database. Apply migrations, seed the Phase 3 records, then run `python manage.py runserver`.
2. Log in as `phase3_demo_customer1`, open **Find services**, search by electrician/plumber/carpenter and Davangere, then open a provider and use **Book Now**. Submit the issue, service address, phone, and appointment details.
3. Log in as the matching provider in a second browser/private window. Open the dashboard or **All bookings**, accept the pending request, verify **Call Customer** links to the submitted customer number, then start and complete the service.
4. Return to the customer session and open **My Bookings**. Confirm the status update, submit one star rating and written review, then open the provider profile to see its average and feedback.
5. Sign in as `phase3_demo_admin` at `/staff/login/`. Show the customer/provider/booking totals, status counts, review and complaint sections, and use the staff pages to manage bookings or categories. Passwords are never displayed in these pages.

## Deploying to Vercel with Neon

Vercel automatically detects this Django project from `manage.py`, resolves `config.wsgi:application`, and collects static files because `STATIC_ROOT` is configured. The repository root is the Vercel Root Directory; no separate `vercel.json`, API wrapper, custom build command, or output directory is required. `.python-version` pins the Vercel Python runtime to 3.13. `requirements.txt` includes Django, the psycopg PostgreSQL driver, and WhiteNoise. WhiteNoise remains enabled for local/`vercel dev` use; Vercel serves collected static assets from its CDN.

In Vercel Project Settings → Environment Variables, configure the Production and Preview environments that you use. Never paste production credentials into a tracked file. Set:

- `DJANGO_SECRET_KEY`: a unique, long random secret; do not commit it.
- `DJANGO_DEBUG`: `False`.
- `DATABASE_TARGET`: `neon`.
- Either `DATABASE_URL` (recommended; use the connection string supplied by Neon) **or** `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`.
- `DB_SSLMODE`: `require` when using individual `DB_*` values. A Neon `DATABASE_URL` also receives SSL mode `require` by default.
- `DJANGO_ALLOWED_HOSTS`: optional comma-separated hostnames for any custom domains. Vercel's `VERCEL_URL` and `VERCEL_PROJECT_PRODUCTION_URL` are added automatically, along with this project's current Vercel hostname.
- `CSRF_TRUSTED_ORIGINS`: optional comma-separated HTTPS origins for custom domains (for example, `https://findora.example.com`). HTTPS origins for the detected Vercel deployment hostnames are added automatically.

The configured Findora deployment origin `https://findora-457w.vercel.app` is included in both allowed hosts and trusted CSRF origins. HTTPS redirects and secure session/CSRF cookies remain enabled for non-debug deployments; keep CSRF middleware and template tokens enabled for every POST form.

Vercel needs these variables available during its build as well as runtime because Django settings are loaded when it discovers the WSGI application and collects static files. The settings default to development mode and the local PostgreSQL connection on a regular local run, but default to `DEBUG=False` and Neon on Vercel. Production startup fails clearly if the secret key or required PostgreSQL variables are missing. `.env.local`, `.env`, `.vercel`, local SQLite files, and the demo credential CSV are ignored by Git; `.env.example` contains placeholders only. Confirm that sensitive files are not tracked with `git ls-files -- .env.local .env.production findora_demo_credentials.csv`.

Vercel deployments use HTTPS-only redirects, secure session/CSRF cookies, and a one-year HSTS policy by default. `SECURE_HSTS_SECONDS` and `SECURE_HSTS_INCLUDE_SUBDOMAINS` can be adjusted through Vercel environment variables. HSTS preload is off by default; enable `SECURE_HSTS_PRELOAD=True` only after confirming the domain and all its subdomains are permanently HTTPS.

Before changing Neon, verify the connection and inspect its existing schema and records. Do not run migrations or transfer local data until the target is confirmed and any existing-table or primary-key conflicts are understood; obtain approval before overwriting or deleting existing Neon records. Once that review is complete, set `DATABASE_TARGET=neon` for a local command (or configure Vercel's Neon variables) and apply only the reviewed migrations. Do not run migrations as part of every Vercel build or reset the database. Django's system checks alone do not prove database connectivity.

Profile photos use Django's local filesystem media storage in development. The account photo endpoint requires authentication and serves only the signed-in user's image; photos for verified, active providers are also served publicly on their provider cards and profiles. The selected local-only storage does not provide durable profile-photo persistence on Vercel; configure durable object storage before relying on uploads in a deployed environment.

Password reset uses Django's built-in time-limited token flow and the configured email backend. Local development defaults to the console backend. Configure `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` and the `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS` or `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL` environment variables for real email delivery. Keep mail credentials in deployment secrets, not in source control.

## Deployment notes

For Render or another HTTPS host:

- Set `DJANGO_DEBUG=False`, a unique `DJANGO_SECRET_KEY`, and the production hostname in `DJANGO_ALLOWED_HOSTS`.
- Set `CSRF_TRUSTED_ORIGINS` to comma-separated HTTPS origins.
- Set all `DB_*` variables to the managed PostgreSQL connection details; use `DB_SSLMODE=require` if the host requires TLS.
- Use `pip install -r requirements.txt && python manage.py collectstatic --noinput` as the build command, `python manage.py migrate` as the release command, and `gunicorn config.wsgi:application` as the start command.
- WhiteNoise serves compressed static assets.
- Use HTTPS and verify the production security checklist before accepting real users.

No live payment processing, map/geocoding, AI provider, external identity verification, or SMS integration is configured. The recommendation ordering is deterministic local logic based on locality when known, actual public ratings, and reviews.
