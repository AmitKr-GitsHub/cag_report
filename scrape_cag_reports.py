#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = 'https://cag.gov.in'
LIST_URL = BASE_URL + '/en/audit-report'
OUT_DIR = Path('output')
CSV_PATH = OUT_DIR / 'cag_audit_reports.csv'
JSON_PATH = OUT_DIR / 'cag_audit_reports.json'
SUMMARY_PATH = OUT_DIR / 'scrape_summary.json'
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0 Safari/537.36'
MAX_WORKERS = 12
TIMEOUT = 45
_thread_local = threading.local()


def get_session() -> requests.Session:
    session = getattr(_thread_local, 'session', None)
    if session is None:
        session = requests.Session()
        session.headers.update({'User-Agent': USER_AGENT})
        _thread_local.session = session
    return session


def fetch(url: str, retries: int = 4) -> str:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            response = get_session().get(url, timeout=TIMEOUT)
            response.raise_for_status()
            return response.text
        except requests.RequestException as err:
            last_err = err
            if attempt == retries:
                raise
            time.sleep(attempt)
    raise RuntimeError(f'Unable to fetch {url}: {last_err}')


def text(node) -> str:
    if not node:
        return ''
    return ' '.join(node.get_text(' ', strip=True).split())


def parse_listing_page(page_no: int) -> Dict:
    url = LIST_URL if page_no == 1 else f'{LIST_URL}?page={page_no}'
    soup = BeautifulSoup(fetch(url), 'lxml')
    pagination_text = text(soup.select_one('.paginationText p'))
    listings: List[Dict] = []
    for item in soup.select('.AuditReportlisting'):
        detail_anchor = item.select_one('.reportDetail a[href*="/en/audit-report/details/"]')
        if not detail_anchor:
            continue
        href = detail_anchor.get('href', '')
        report_id = href.rstrip('/').split('/')[-1]
        listing_date = text(item.select_one('.dateFirst .dtn'))
        report_type = text(item.select_one('.reportType span'))
        icon = item.select_one('.reportIcon img')
        location_title = (icon.get('title') or '').strip() if icon else ''
        location = text(item.select_one('.reportIcon h5')) or location_title
        description = text(item.select_one('.reportDetail p'))
        sector_values = [text(div) for div in item.select('.sectorDetail div') if text(div) and text(div).lower() != 'sector:']
        listings.append({
            'report_id': report_id,
            'detail_url': urljoin(BASE_URL, href),
            'listing_page': page_no,
            'listing_date': listing_date,
            'report_type': report_type,
            'location': location,
            'location_title': location_title,
            'listing_title': text(detail_anchor),
            'description': description,
            'sector': sector_values[-1] if sector_values else '',
        })
    return {'url': url, 'pagination_text': pagination_text, 'listings': listings}


def parse_pagination(pagination_text: str) -> Dict:
    # Example: Page 1 of 265, showing 10 records out of 2,645 total
    import re
    match = re.search(r'Page\s+(\d+)\s+of\s+(\d+),\s+showing\s+(\d+)\s+records\s+out\s+of\s+([\d,]+)\s+total', pagination_text)
    if not match:
        raise ValueError(f'Unexpected pagination text: {pagination_text!r}')
    return {
        'page': int(match.group(1)),
        'pages': int(match.group(2)),
        'showing': int(match.group(3)),
        'total': int(match.group(4).replace(',', '')),
    }


def parse_detail_page(listing: Dict) -> Dict:
    soup = BeautifulSoup(fetch(listing['detail_url']), 'lxml')
    labels: Dict[str, str] = {}
    for label_node in soup.select('.auditRightLable .labelTitleBold'):
        value_node = label_node.find_next_sibling('div', class_='labelItemBold')
        key = text(label_node).rstrip(':')
        value = text(value_node)
        if key:
            labels[key] = value
    sector_block = soup.select_one('.sectorSingleAudit')
    sector_text = text(sector_block)
    if sector_text.lower().startswith('sector'):
        sector_text = sector_text[len('sector'):].strip(' :')
    download_anchor = soup.select_one('.resport-button a[href]')
    government_type = labels.get('Government Type', '')
    return {
        **listing,
        'report_title': text(soup.select_one('.singTitle')) or listing['listing_title'],
        'location': text(soup.select_one('.reportIcon h5')) or listing['location'],
        'sector': sector_text or listing['sector'],
        'government_type': government_type,
        'report_tabled_date': labels.get('Date on which Report Tabled', ''),
        'report_sent_to_government_date': labels.get('Date of sending the report to Government', ''),
        'download_url': urljoin(BASE_URL, download_anchor.get('href')) if download_anchor else '',
        'detail_fields': labels,
    }


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    first_page = parse_listing_page(1)
    pagination = parse_pagination(first_page['pagination_text'])
    total_pages = pagination['pages']
    expected_total = pagination['total']
    all_listings = list(first_page['listings'])

    print(f'Found {expected_total} reports across {total_pages} pages', flush=True)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(parse_listing_page, page_no): page_no for page_no in range(2, total_pages + 1)}
        for future in as_completed(futures):
            page_no = futures[future]
            result = future.result()
            all_listings.extend(result['listings'])
            if page_no % 25 == 0 or page_no == total_pages:
                print(f'Fetched listing page {page_no}/{total_pages}', flush=True)

    all_listings.sort(key=lambda row: int(row['report_id']))
    if len(all_listings) != expected_total:
        raise RuntimeError(f'Listing count mismatch: expected {expected_total}, got {len(all_listings)}')
    if len({row['report_id'] for row in all_listings}) != expected_total:
        raise RuntimeError('Found duplicate report ids in listing pages')

    detailed_rows: List[Dict] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(parse_detail_page, listing): listing['report_id'] for listing in all_listings}
        for idx, future in enumerate(as_completed(futures), start=1):
            detailed_rows.append(future.result())
            if idx % 100 == 0 or idx == expected_total:
                print(f'Fetched detail pages {idx}/{expected_total}', flush=True)

    detailed_rows.sort(key=lambda row: int(row['report_id']))

    fieldnames = [
        'report_id', 'detail_url', 'listing_page', 'listing_date', 'report_tabled_date',
        'report_sent_to_government_date', 'report_title', 'description', 'sector', 'report_type',
        'location', 'location_title', 'government_type', 'download_url', 'detail_fields'
    ]

    with CSV_PATH.open('w', newline='', encoding='utf-8') as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        for row in detailed_rows:
            output_row = dict(row)
            output_row['detail_fields'] = json.dumps(row['detail_fields'], ensure_ascii=False, sort_keys=True)
            writer.writerow({key: output_row.get(key, '') for key in fieldnames})

    with JSON_PATH.open('w', encoding='utf-8') as fp:
        json.dump(detailed_rows, fp, ensure_ascii=False, indent=2)

    summary = {
        'scraped_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'source_url': LIST_URL,
        'total_pages': total_pages,
        'total_reports': expected_total,
        'csv_path': str(CSV_PATH),
        'json_path': str(JSON_PATH),
        'distinct_report_types': sorted({row['report_type'] for row in detailed_rows if row['report_type']}),
        'distinct_government_types': sorted({row['government_type'] for row in detailed_rows if row['government_type']}),
    }
    with SUMMARY_PATH.open('w', encoding='utf-8') as fp:
        json.dump(summary, fp, ensure_ascii=False, indent=2)

    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
