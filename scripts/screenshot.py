"""Take dashboard screenshots for the README (dev tool, not part of the app).

Requires the Playwright chromium build:
    python3 -m venv .shot-venv
    .shot-venv/bin/pip install playwright
    .shot-venv/bin/playwright install chromium
    .shot-venv/bin/python scripts/screenshot.py

The Tetrascope server must be running on http://127.0.0.1:8000 first.
"""

import asyncio

from playwright.async_api import async_playwright


async def main() -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 1000})
        await page.goto("http://127.0.0.1:8000/", wait_until="networkidle")
        await page.wait_for_selector("text=TRUSTWORTHY", timeout=90000)
        await page.wait_for_selector("text=GOOGLX", timeout=90000)
        await page.wait_for_timeout(2000)
        await page.screenshot(path="docs/screenshots/dashboard-top.png")
        await page.screenshot(path="docs/screenshots/dashboard-full.png", full_page=True)
        await browser.close()
        print("screenshots saved to docs/screenshots/")


if __name__ == "__main__":
    asyncio.run(main())
