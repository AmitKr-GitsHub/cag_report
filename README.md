# CAG audit report scrape

This repository contains a scraper for the Comptroller and Auditor General of India audit reports listing at `https://cag.gov.in/en/audit-report` and the exported dataset produced from that scrape.

## Files

- `requirements.txt`: Python dependencies needed to run the scraper.
- `scrape_cag_reports.py`: fetches all paginated listing pages, follows each report detail page, and exports the combined results to CSV and JSON.
- `output/cag_audit_reports.csv`: flattened report dataset.
- `output/cag_audit_reports.json`: full JSON dataset with the raw labeled detail fields captured from each report page.
- `output/scrape_summary.json`: scrape timestamp, source URL, total page/report counts, and distinct report/government types.

## Running the scraper

Install dependencies and run:

```bash
pip install -r requirements.txt
python -u scrape_cag_reports.py
```

## Exported fields

The CSV export includes these columns:

- `report_id`
- `detail_url`
- `listing_page`
- `listing_date`
- `report_tabled_date`
- `report_sent_to_government_date`
- `report_title`
- `description`
- `sector`
- `report_type`
- `location`
- `location_title`
- `government_type`
- `download_url`
- `detail_fields` (JSON-encoded key/value labels scraped from the detail page)

## Latest scrape in this repo

The current exported dataset contains `2,645` reports scraped from `265` listing pages.
