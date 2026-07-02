
import importlib
from pathlib import Path
from urllib.parse import urlparse

import requests

url = "https://www.europarl.europa.eu/doceo/document/PV-10-2026-06-15-RCV_EN.xml"


def output_path_from_url(target_url: str) -> Path:
    filename = Path(urlparse(target_url).path).name or "document.xml"
    out_dir = Path("xml")
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / filename


def is_waf_challenge(response: requests.Response) -> bool:
    waf_action = response.headers.get("x-amzn-waf-action", "").strip().lower()
    body_lower = response.text[:4000].lower()

    return (
        waf_action == "challenge"
        or response.status_code in {202, 403}
        or "awswafintegration" in body_lower
        or "javascript is disabled" in body_lower
        or "verify that you're not a robot" in body_lower
    )


def fetch_with_requests(target_url: str) -> requests.Response:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "application/xml,text/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.europarl.europa.eu/",
    }
    return requests.get(target_url, headers=headers, timeout=30)


def fetch_with_playwright(target_url: str) -> tuple[int, str]:
    try:
        sync_api = importlib.import_module("playwright.sync_api")
        sync_playwright = getattr(sync_api, "sync_playwright")
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required for WAF fallback. Install with: pip install playwright "
            "and run: python -m playwright install chromium"
        ) from exc

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            locale="en-US",
        )
        page = context.new_page()

        # Prime a normal session first.
        page.goto("https://www.europarl.europa.eu/portal/en", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)

        # Hit the protected endpoint once so the challenge script can issue a token.
        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            # The endpoint can trigger a download flow and abort navigation in Playwright.
            pass
        page.wait_for_timeout(2000)

        last_status = 0
        last_text = ""

        for attempt in range(6):
            result = page.evaluate(
                """
                async (downloadUrl) => {
                    const response = await fetch(downloadUrl, {
                        method: 'GET',
                        credentials: 'include',
                        headers: { 'Accept': 'application/xml,text/xml,*/*' }
                    });
                    const text = await response.text();
                    return { status: response.status, text };
                }
                """,
                target_url,
            )

            last_status = result["status"]
            last_text = result["text"]
            if last_status == 200 and last_text.lstrip().startswith("<?xml"):
                context.close()
                browser.close()
                return last_status, last_text

            if attempt < 5:
                page.wait_for_timeout(1000 * (attempt + 1))

        context.close()
        browser.close()
        return last_status, last_text


def save_xml(xml_text: str, out_path: Path) -> None:
    out_path.write_text(xml_text, encoding="utf-8")


def scrape(target_url: str) -> int:
    out_path = output_path_from_url(target_url)

    try:
        response = fetch_with_requests(target_url)
    except requests.RequestException as exc:
        print(f"Direct request failed: {exc}")
        response = None

    if response is not None and response.status_code == 200 and not is_waf_challenge(response):
        save_xml(response.text, out_path)
        print(f"Downloaded via requests to {out_path} ({len(response.text)} characters).")
        return out_path

    if response is not None and is_waf_challenge(response):
        print("WAF challenge detected. Retrying with browser-capable fallback...")
    else:
        status = response.status_code if response is not None else "n/a"
        print(f"Requests fetch did not return usable XML (status={status}). Trying browser fallback...")

    try:
        browser_status, xml_text = fetch_with_playwright(target_url)
    except Exception as exc:
        print(f"Browser fallback failed: {exc}")
        if response is not None:
            print(f"Original status: {response.status_code}")
            print(f"Original headers: {dict(response.headers)}")
        raise RuntimeError("Browser fallback failed. Ensure Playwright is installed and Chromium is set up.")

    if browser_status == 200 and xml_text.strip().startswith("<?xml"):
        save_xml(xml_text, out_path)
        print(f"Downloaded via browser fallback to {out_path} ({len(xml_text)} characters).")
        return out_path

    if browser_status == 404:
        print(f"Browser fallback returned 404. The document may not exist for the given date.")
        return None
    
    raise RuntimeError(f"Browser fallback returned non-XML or bad status ({browser_status}).")
