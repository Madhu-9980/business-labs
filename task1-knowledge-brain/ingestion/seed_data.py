from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SeedImage:
    image_url: str
    alt_text: str
    surrounding_text: str
    vision_description: str


@dataclass(frozen=True)
class SeedArticle:
    url: str
    title: str
    category: str
    folder: str
    lastmod: str
    html: str
    images_meta: list[SeedImage]


# Representative Brilliant Directories Solution Center articles covering:
# search settings, payment gateways, design/logo, refunds/cancellations, checkout/webhooks,
# mobile display, and screenshot-only UI settings.
SEED_ARTICLES: list[SeedArticle] = [
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000010123-how-to-upload-or-change-website-logo",
        title="How to Upload or Change Your Website Logo",
        category="Design & Branding",
        folder="General Design Settings",
        lastmod="2026-11-15",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Design &amp; Branding</a><a href="#">General Design Settings</a></nav>
        <h1>How to Upload or Change Your Website Logo</h1>
        <article class="article-body">
          <h2>Steps to Update the Header Logo</h2>
          <p>To replace your site logo, open the Admin Dashboard and navigate to Settings then Design Settings.</p>
          <ol>
            <li>Go to Settings &gt; Design Settings in the left sidebar.</li>
            <li>Click the General tab and locate the Website Logo &amp; Favicon section.</li>
            <li>Click Upload New Image under Header Logo and select a PNG or SVG file (recommended max height 90px).</li>
            <li>Click Save Changes at the bottom right to publish immediately.</li>
          </ol>
          <img src="https://support.brilliantdirectories.com/assets/logo-design-settings.png" alt="Design Settings Header Logo Upload Panel" />
          <h2>Logo Sizing and Mobile Behavior</h2>
          <p>Enable the Mobile Logo Resize toggle if your desktop logo appears clipped on screens under 768px.</p>
        </article>
        </body></html>
        """,
        images_meta=[
            SeedImage(
                image_url="https://support.brilliantdirectories.com/assets/logo-design-settings.png",
                alt_text="Design Settings Header Logo Upload Panel",
                surrounding_text="Click Upload New Image under Header Logo and select a PNG or SVG file",
                vision_description=(
                    "Screenshot of Brilliant Directories Admin > Settings > Design Settings > General tab. "
                    "Shows field 'Header Logo', button 'Upload Logo Image (Recommended 280x80px)', "
                    "toggle 'Enable Sticky Header Logo', and green 'Save Changes' button at top right."
                ),
            )
        ],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000020450-configuring-member-search-filters-and-location-radius",
        title="Configuring Member Search Filters and Location Radius",
        category="Search & Member Listings",
        folder="Search Settings",
        lastmod="2026-11-28",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Search &amp; Member Listings</a><a href="#">Search Settings</a></nav>
        <h1>Configuring Member Search Filters and Location Radius</h1>
        <article class="article-body">
          <h2>Built-In Search Filter Options</h2>
          <p>Brilliant Directories includes built-in search widgets for Top Category, Sub Category, Location (Google Maps Autocomplete), and Keyword matching without custom code.</p>
          <h2>Enabling Sidebar Facet Filters</h2>
          <p>Navigate to Settings &gt; Advanced Settings and search for Search Results Sidebar Filters. You can enable category dropdowns, verified-only toggles, and distance radius options (5, 10, 25, 50, 100 miles).</p>
          <img src="https://support.brilliantdirectories.com/assets/search-sidebar-filters.png" alt="Search Sidebar Filters Screenshot" />
          <h2>Search Ranking and Limitations</h2>
          <p>Built-in search ranks members by Membership Plan Search Priority first, then proximity. Semantic AI vector search or natural-language typo tolerance across custom fields is not built in and requires a custom integration or third-party search widget.</p>
        </article>
        </body></html>
        """,
        images_meta=[
            SeedImage(
                image_url="https://support.brilliantdirectories.com/assets/search-sidebar-filters.png",
                alt_text="Search Sidebar Filters Screenshot",
                surrounding_text="Settings > Advanced Settings and search for Search Results Sidebar Filters",
                vision_description=(
                    "Screenshot of Advanced Settings showing toggle 'enable_search_sidebar_filters = On', "
                    "dropdown 'Default Search Radius Unit' set to 'Miles (5, 10, 25, 50, 100)', "
                    "and checkbox 'Sort Results by Membership Plan Priority First'."
                ),
            )
        ],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000030811-connecting-stripe-or-paypal-payment-gateway",
        title="Connecting Stripe or PayPal Payment Gateway",
        category="Payments & Billing",
        folder="Payment Gateways",
        lastmod="2026-12-01",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Payments &amp; Billing</a><a href="#">Payment Gateways</a></nav>
        <h1>Connecting Stripe or PayPal Payment Gateway</h1>
        <article class="article-body">
          <h2>Supported Payment Gateways</h2>
          <p>Brilliant Directories natively supports Stripe, PayPal Express, Authorize.net, and Braintree for recurring member subscriptions and one-time digital product checkouts.</p>
          <h2>How to Connect Stripe</h2>
          <ol>
            <li>Open Finance &gt; Payment Settings in the Admin Sidebar.</li>
            <li>Select Stripe from the Active Gateway dropdown.</li>
            <li>Paste your Live Publishable Key and Live Secret Key from your Stripe Dashboard.</li>
            <li>Copy the Webhook Endpoint URL shown on screen into Stripe Webhooks for invoice.payment_succeeded and customer.subscription.deleted.</li>
          </ol>
          <img src="https://support.brilliantdirectories.com/assets/stripe-webhook-settings.png" alt="Stripe Payment Settings and Webhook URL" />
          <h2>Troubleshooting Failed Payments</h2>
          <p>If recurring payments fail after updating keys, verify that Test Mode is toggled Off and that the Stripe webhook signing secret matches the Webhook Secret field in Payment Settings.</p>
        </article>
        </body></html>
        """,
        images_meta=[
            SeedImage(
                image_url="https://support.brilliantdirectories.com/assets/stripe-webhook-settings.png",
                alt_text="Stripe Payment Settings and Webhook URL",
                surrounding_text="Finance > Payment Settings in the Admin Sidebar",
                vision_description=(
                    "Screenshot of Finance > Payment Settings screen. Displays fields 'Gateway Mode: Live / Test', "
                    "'Publishable Key', 'Secret Key', 'Webhook Signing Secret (whsec_...)', "
                    "and a green 'Test Gateway Connection' button."
                ),
            )
        ],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000040990-issuing-refunds-and-canceling-member-subscriptions",
        title="Issuing Refunds and Canceling Member Subscriptions",
        category="Payments & Billing",
        folder="Invoices & Refunds",
        lastmod="2026-11-20",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Payments &amp; Billing</a><a href="#">Invoices &amp; Refunds</a></nav>
        <h1>Issuing Refunds and Canceling Member Subscriptions</h1>
        <article class="article-body">
          <h2>How to Issue a Refund in the Admin</h2>
          <p>Admins can refund a paid invoice from Finance &gt; Transaction History by clicking Actions &gt; Issue Refund next to the invoice.</p>
          <h2>Platform Billing vs Member Refunds</h2>
          <p>Important: Directory owners manage refunds for their own end-members via their connected payment gateway. Requests for refunds on Brilliant Directories SaaS platform plans or custom services require manual billing team review under the terms of service and cannot be automatically approved by support bots.</p>
          <h2>Canceling Recurring Subscriptions</h2>
          <p>To cancel a member's recurring plan without deleting their profile, go to Members &gt; Search Members, click Actions &gt; Quick Edit, and set Subscription Status to Cancelled.</p>
        </article>
        </body></html>
        """,
        images_meta=[],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000050112-customizing-automated-email-templates-and-order-notifications",
        title="Customizing Automated Email Templates and Order Notifications",
        category="Emails & Notifications",
        folder="Email Templates",
        lastmod="2026-12-03",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Emails &amp; Notifications</a><a href="#">Email Templates</a></nav>
        <h1>Customizing Automated Email Templates and Order Notifications</h1>
        <article class="article-body">
          <h2>Editing System Email Templates</h2>
          <p>All transactional emails (welcome emails, invoice receipts, password resets, and lead alerts) can be customized in Emails &gt; Email Templates without writing code.</p>
          <h2>Webhook &amp; Order Notification Triggers</h2>
          <p>You can attach outgoing webhooks to Signup, Paid Order, and Lead Submitted events under Developer Hub &gt; Webhooks to notify external CRMs or SMS tools.</p>
          <p>Note: Multi-step abandoned cart SMS sequences are not built in natively and require a Zapier or custom webhook workflow.</p>
        </article>
        </body></html>
        """,
        images_meta=[],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000060331-mobile-responsive-layout-and-menu-settings",
        title="Mobile Responsive Layout and Menu Settings",
        category="Design & Branding",
        folder="Mobile Settings",
        lastmod="2026-12-05",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Design &amp; Branding</a><a href="#">Mobile Settings</a></nav>
        <h1>Mobile Responsive Layout and Menu Settings</h1>
        <article class="article-body">
          <h2>Built-In Mobile Responsiveness</h2>
          <p>Every Brilliant Directories theme uses a responsive Bootstrap grid. You can adjust mobile header padding, sticky mobile search bar visibility, and slide-out menu colors under Settings &gt; Design Settings &gt; Mobile View.</p>
          <img src="https://support.brilliantdirectories.com/assets/mobile-view-settings.png" alt="Mobile View Design Settings" />
          <h2>Custom Mobile App or Native iOS/Android</h2>
          <p>Design Settings covers responsive mobile web browsers only. Packaging a native iOS/Android app wrapper is not included in standard settings.</p>
        </article>
        </body></html>
        """,
        images_meta=[
            SeedImage(
                image_url="https://support.brilliantdirectories.com/assets/mobile-view-settings.png",
                alt_text="Mobile View Design Settings",
                surrounding_text="Settings > Design Settings > Mobile View",
                vision_description=(
                    "Screenshot of Design Settings > Mobile View panel showing toggles: "
                    "'Show Sticky Search Bar on Mobile = Yes', 'Mobile Slide-Out Menu Position = Left', "
                    "and 'Hide Homepage Hero Background on Mobile = No'."
                ),
            )
        ],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000070445-custom-domain-ssl-and-dns-setup",
        title="Custom Domain SSL and DNS Setup",
        category="Domains & Hosting",
        folder="DNS & SSL",
        lastmod="2026-11-18",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Domains &amp; Hosting</a><a href="#">DNS &amp; SSL</a></nav>
        <h1>Custom Domain SSL and DNS Setup</h1>
        <article class="article-body">
          <h2>Pointing Your Domain</h2>
          <p>Update your domain's A record to your site IP shown in Settings &gt; Domain Manager and add a CNAME for www pointing to your root domain.</p>
          <h2>Automatic Free SSL Certificate</h2>
          <p>Once DNS propagates (usually 15 to 60 minutes), click Activate SSL Certificate in Domain Manager to provision Let's Encrypt HTTPS automatically.</p>
        </article>
        </body></html>
        """,
        images_meta=[],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000080550-checkout-fields-and-promo-coupon-codes",
        title="Checkout Fields and Promo Coupon Codes",
        category="Payments & Billing",
        folder="Checkout & Coupons",
        lastmod="2026-12-06",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Payments &amp; Billing</a><a href="#">Checkout &amp; Coupons</a></nav>
        <h1>Checkout Fields and Promo Coupon Codes</h1>
        <article class="article-body">
          <h2>Adding Custom Checkout Fields</h2>
          <p>You can add custom billing or onboarding fields to the signup checkout page via Toolbox &gt; Form Manager by editing the Member Sign Up form.</p>
          <h2>Creating Discount Coupon Codes</h2>
          <p>Under Finance &gt; Coupon Codes, create percentage or fixed-amount promo codes with expiration dates and plan restrictions.</p>
          <p>Multi-currency dynamic checkout conversion (displaying local EUR/GBP/INR prices simultaneously) is a limitation and requires custom currency plugin development.</p>
        </article>
        </body></html>
        """,
        images_meta=[],
    ),
    SeedArticle(
        url="https://support.brilliantdirectories.com/support/solutions/articles/12000090101-member-import-csv-and-api-webhooks",
        title="Member Import CSV and API Webhooks",
        category="Members & Data",
        folder="Importing & API",
        lastmod="2026-12-02",
        html="""
        <html><body>
        <nav class="breadcrumb"><a href="#">Members &amp; Data</a><a href="#">Importing &amp; API</a></nav>
        <h1>Member Import CSV and API Webhooks</h1>
        <article class="article-body">
          <h2>Importing Members via CSV</h2>
          <p>Go to Members &gt; Import Members to upload a UTF-8 CSV file. Map columns to first_name, last_name, email, company, and subscription_id.</p>
          <h2>REST API Access</h2>
          <p>Generate an API Key under Developer Hub &gt; API Keys to create, update, or search member records programmatically.</p>
          <table>
            <tr><th>Endpoint</th><th>Method</th><th>Purpose</th></tr>
            <tr><td>/api/v2/user/create</td><td>POST</td><td>Create a new member account</td></tr>
            <tr><td>/api/v2/user/search</td><td>GET</td><td>Query members by category or location</td></tr>
          </table>
        </article>
        </body></html>
        """,
        images_meta=[],
    ),
]
