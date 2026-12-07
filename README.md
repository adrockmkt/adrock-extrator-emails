# Website Email Scraper: extract emails from any website and its internal pages

**Ad Rock Email Extractor** finds the public email addresses published on a website. Give it one or more URLs and it visits the homepage and the internal pages (contact, about, team, footer links), then returns a clean list of **unique emails** with the page where each one was found, ready to download as CSV, Excel or JSON.

Use it to build lead lists, find the contact email of companies, NGOs, schools, associations or media outlets, enrich a spreadsheet of websites, or check which emails your own site exposes.

## Why use this email extractor

- **Unique results, fair price.** Each email is returned once per run, even if it appears in the footer of every page. You pay only for distinct emails.
- **Finds hidden emails.** Reads `mailto:` links and decodes emails protected by Cloudflare's email obfuscation, not just the visible text.
- **Clean data.** Drops false positives such as image file names (`logo@2x.png`), placeholder addresses (`example.com`) and tracking addresses (Sentry, Wix).
- **Fast and controllable.** Fetches pages in parallel, with limits on pages per website, crawl depth and concurrency.
- **Works on sites that block bots.** Uses Apify Proxy by default.
- **Many websites in one run.** Paste a list of URLs, one per line.

## How to use it

1. Click **Try for free** (or **Start** in Apify Console).
2. Paste the websites in **Website URLs**, one per line. `https://` is optional.
3. Optionally adjust the limits (see below).
4. Click **Start**. When the run finishes, open the **Output** tab and export the table as CSV, Excel or JSON, or download `emails.csv`.

## Input

| Field | Default | What it does |
|---|---|---|
| **Website URLs** (`urls`) | `https://adrock.com.br` | Websites to crawl, one per line. |
| **Max pages per website** (`maxPagesPerSite`) | 50 | Maximum pages fetched on each website, homepage included. |
| **Max crawl depth** (`maxDepth`) | 1 | 0 = only the start URL; 1 = start URL plus the pages it links to; 2 = one level further. |
| **Max concurrency** (`maxConcurrency`) | 10 | Pages of the same website fetched at the same time. Lower it if a site blocks you. |
| **Proxy configuration** (`proxyConfiguration`) | Apify Proxy | Proxy used for all requests. |

Input example (JSON):

```json
{
  "urls": ["https://example.org", "anothersite.com"],
  "maxPagesPerSite": 30,
  "maxDepth": 1
}
```

Tip: most contact emails are on the homepage, the footer or a page one click away, so depth 1 with 20 to 50 pages per site is usually enough and keeps runs cheap.

## Output

One row per unique email:

```json
{
  "email": "contact@example.org",
  "url": "https://example.org/contact",
  "group": "1-50"
}
```

- `email`: the address, in lowercase.
- `url`: the first page where it was found.
- `group`: batch of 50 results (1-50, 51-100, ...), handy to split large lists.

The same rows are saved as `emails.csv` in the run's key-value store.

## Pricing

Pay per result: **$3.00 per 1,000 unique emails**. You are charged only for the emails returned; pages without emails add no result charges.

## Good to know

- The Actor reads the HTML served by the website. Emails that appear only after JavaScript runs, inside images or behind a login are not found.
- It extracts only emails that are publicly published. Make sure your use of the data complies with the privacy and anti-spam laws that apply to you (for example GDPR, LGPD or CAN-SPAM).
- Websites that block crawlers may return fewer results; lowering **Max concurrency** usually helps.

## FAQ

**Does it find emails on every page of a big website?**
It fetches up to **Max pages per website** pages, starting from the URL you give and following links on the same domain up to **Max crawl depth**. Raise both for a deeper crawl.

**Will the same email be charged twice?**
No. Each email is stored once per run, even when it appears on many pages or on several of the input websites.

**Can I run it on a schedule or through the API?**
Yes, like any Apify Actor: use Schedules, the API tab or integrations (Google Sheets, Zapier, Make, webhooks).

## Development

```text
.actor/
  actor.json            Actor definition (title, schemas)
  input_schema.json     Input form
  dataset_schema.json   Dataset fields and the Output table view
  output_schema.json    Output tab: dataset view and emails.csv
extrator.py             Crawler and email extraction
requirements.txt        Python dependencies
Dockerfile              Build image
```

Run locally with the Apify CLI: `apify run --input '{"urls": ["https://example.org"]}'`.

## Contact

Developed by Rafael Marques Lins, Ad Rock Digital Mkt.
Email: rafael@adrock.com.br · WhatsApp: [chat](https://wa.me/5541991255859) · Website: https://adrock.com.br

---

## Resumo em português

O **Ad Rock Email Extractor** encontra os e-mails públicos de um ou mais sites, na página inicial e nas páginas internas, e devolve uma lista de **e-mails únicos** com a página onde cada um apareceu, pronta para exportar em CSV, Excel ou JSON. Cada e-mail é cobrado uma vez só por execução. Informe os sites em **Website URLs** (um por linha) e ajuste, se quiser, o limite de páginas por site, a profundidade e a concorrência.
