# Meta setup checklist (your part)

Do this in parallel with development: the code runs on the built-in simulator (`META_MODE=fake`)
until these steps are done. Meta's screens and names change often, so if a menu has moved,
search the Meta for Developers docs for the item name.

Estimated time: 1–2 hours of clicking, plus waiting for business verification (days to weeks).

## 1. Business portfolio (Business Manager)

- [ ] Open https://business.facebook.com and confirm you have a business portfolio for your organisation.
- [ ] Confirm the **ad accounts** you want in the MVP are owned by (or shared with) this business.
- [ ] Confirm the **Facebook Pages** that run the lead forms are in the same business.
- [ ] Start **business verification** now (Business Settings → Security Center). You don't need it for
      your own accounts on day 1, but you will need it before serving other agencies, and it takes time.

## 2. Create the Meta app

- [ ] Go to https://developers.facebook.com/apps → **Create app** → choose the **Business** type
      and connect it to your business portfolio.
- [ ] Add the **Marketing API** and **Webhooks** products.
- [ ] In App settings → Basic, fill in: privacy policy URL, user data deletion URL (or callback),
      app icon and category. These are needed to switch the app to Live mode.
- [ ] Copy **App ID** and **App Secret** into `backend/.env` (`META_APP_ID`, `META_APP_SECRET`).
- [ ] Note the Graph API version shown in the dashboard → `META_API_VERSION`.

## 3. System user and access token (not tied to any employee)

- [ ] Business Settings → Users → **System users** → Add → role **Admin**.
- [ ] **Assign assets** to the system user:
  - each MVP ad account → full control (manage campaigns),
  - each Page that runs lead forms → including leads access.
- [ ] Add the system user to your app (Business Settings → Accounts → Apps → your app → add people).
- [ ] **Generate token** for the system user, select your app, and tick these permissions:
  `ads_read`, `ads_management`, `leads_retrieval`, `pages_show_list`, `pages_read_engagement`,
  `pages_manage_metadata`, `pages_manage_ads`, `business_management`.
  Choose the non-expiring option if offered.
- [ ] Keep the token somewhere safe (password manager). You'll paste it once into AgencyPilot; it is
      stored encrypted and never shown again.

## 4. Leads access

- [ ] Business Settings → Integrations → **Leads Access**: for each Page, make sure the system user / app
      is allowed to access leads. If you skip this, lead retrieval returns permission errors even with
      `leads_retrieval` granted.

## 5. Webhooks (instant lead delivery)

- [ ] Make the backend reachable over HTTPS. For testing: `ngrok http 8000` and use the https URL.
- [ ] App dashboard → Webhooks → select **Page** → Subscribe → callback URL
      `https://<your-domain>/api/v1/webhooks/meta`, verify token = `META_WEBHOOK_VERIFY_TOKEN` from `.env`.
      (The backend answers Meta's verification request automatically.)
- [ ] Subscribe to the **leadgen** field.
- [ ] Subscribe each Page to your app (needs a Page access token with `pages_manage_metadata`):
      `POST /{page-id}/subscribed_apps?subscribed_fields=leadgen`
- [ ] Switch the app to **Live** mode. Real lead webhooks are generally only delivered to Live apps.
- [ ] Check App Review → Permissions and Features. For your own business's assets, Standard Access
      is usually enough; Advanced Access (and App Review) is needed later for other agencies' accounts.

## 6. Connect AgencyPilot to Meta

1. In `backend/.env` set `META_MODE=live` and restart the API and worker.
2. Open http://localhost:8000/docs, log in (`POST /api/v1/auth/login`, then **Authorize**).
3. `POST /api/v1/clients`: create one client per brand or ad account.
4. `POST /api/v1/meta/connections` with `{"label": "BM system user", "access_token": "<token>"}`.
   The response lists the ad accounts it can see and any **missing permissions**.
5. `POST /api/v1/meta/ad-accounts/{id}/link`: map each ad account to its client.
6. `POST /api/v1/meta/sync` with `{"wait": true}`: first sync (30 days of history).
7. **Check the numbers match Ads Manager** for a few ad sets (spend, leads, dates).
8. Send a test lead with the **Lead Ads Testing Tool**
   (https://developers.facebook.com/tools/lead-ads-testing) and confirm it appears in
   `GET /api/v1/clients/{id}/leads` within seconds.
9. Set each client's targets: `PUT /api/v1/clients/{id}/policy` (target CPL, max CPL, limits).

## 7. Before trusting the recommendations

- [ ] Record a 2-week baseline: hours spent on Meta ads per week, CPL and cost per qualified lead.
- [ ] Ask the sales team to mark leads every day (qualified / junk / converted).
- [ ] For the first 2 weeks, review every recommendation, and note whether you'd have made the same call.
