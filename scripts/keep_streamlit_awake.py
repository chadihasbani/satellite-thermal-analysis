#!/usr/bin/env python3
"""Visit the deployed Streamlit app with a real browser and wake it if asleep.

This script is for GitHub Actions keep-alive only. It does not touch the
simulator physics, GUI source, or Python app dependencies.

Exit codes:
  0 — simulator UI verified awake (already up, or woken successfully)
  1 — failed to confirm the live simulator interface
"""

from __future__ import annotations

import argparse
import sys
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://satellite-thermal-analysis.streamlit.app/"

SLEEP_MARKERS = (
    "gone to sleep",
    "zzz",
    "get this app back up",
    "app has gone to sleep",
)

WAKE_BUTTON_NAMES = (
    "Yes, get this app back up!",
    "Yes, get this app back up",
    "Get this app back up",
)

# Signals that the real simulator shell is present (not the sleep landing page).
READY_MARKERS = (
    "Satellite Thermal Analysis",
    "Run Simulation",
)


def _log(message: str) -> None:
    print(message, flush=True)


def _body_text(page) -> str:
    try:
        return page.locator("body").inner_text(timeout=15_000)
    except Exception:
        return page.content()


def _looks_asleep(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in SLEEP_MARKERS)


def _simulator_ready(page) -> bool:
    """True when key simulator UI is visible in the page or an iframe."""
    # Streamlit Community Cloud often puts the app in an iframe.
    contexts = [page, *page.frames]
    for ctx in contexts:
        try:
            title_ok = ctx.get_by_text("Satellite Thermal Analysis", exact=False).count() > 0
            button_ok = ctx.get_by_role("button", name="Run Simulation").count() > 0
            if title_ok and button_ok:
                return True
        except Exception:
            continue
    # Fallback: body text across main page
    text = _body_text(page)
    return all(marker in text for marker in READY_MARKERS)


def _click_wake_if_present(page) -> bool:
    """Click a wake button if found. Returns True if a click was attempted."""
    for name in WAKE_BUTTON_NAMES:
        btn = page.get_by_role("button", name=name)
        try:
            if btn.count() > 0 and btn.first.is_visible():
                _log(f"Sleep screen detected — clicking wake button: {name!r}")
                btn.first.click(timeout=30_000)
                return True
        except Exception as exc:  # noqa: BLE001
            _log(f"Wake button {name!r} click attempt failed: {exc}")
    # Text-based fallback (button role naming can vary)
    text_btn = page.get_by_text("get this app back up", exact=False)
    try:
        if text_btn.count() > 0 and text_btn.first.is_visible():
            _log("Sleep screen detected — clicking wake control via text match")
            text_btn.first.click(timeout=30_000)
            return True
    except Exception as exc:  # noqa: BLE001
        _log(f"Text wake click failed: {exc}")
    return False


def _wait_for_simulator(page, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _simulator_ready(page):
            return True
        page.wait_for_timeout(2_000)
    return False


def visit(url: str, load_timeout_s: float, ready_timeout_s: float, hold_s: float) -> int:
    _log(f"Visiting {url}")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            ignore_https_errors=True,
        )
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=int(load_timeout_s * 1000))
        except PlaywrightTimeoutError:
            _log("ERROR: timed out loading the Streamlit URL (domcontentloaded)")
            browser.close()
            return 1

        # Allow Streamlit shell JS to run and either show sleep UI or app chrome.
        page.wait_for_timeout(5_000)
        initial = _body_text(page)
        asleep = _looks_asleep(initial)
        _log(f"Initial sleep-screen markers present: {asleep}")

        woke = False
        if asleep:
            woke = _click_wake_if_present(page)
            if not woke:
                _log("ERROR: sleep screen appears present, but no wake button was clickable")
                browser.close()
                return 1
            _log("Waiting for app cold-start after wake click…")
            page.wait_for_timeout(5_000)

        ready = _wait_for_simulator(page, ready_timeout_s)
        if not ready:
            snippet = _body_text(page)[:800].replace("\n", " | ")
            _log("ERROR: simulator UI not confirmed after visit/wake")
            _log(f"Page snippet: {snippet}")
            browser.close()
            return 1

        _log("SUCCESS: simulator UI confirmed (title + Run Simulation control)")
        if woke:
            _log("App was asleep and was woken by this visit")
        else:
            _log("App was already awake (or rendered without a sleep screen)")

        # Hold a real browser session briefly so Streamlit can register WebSocket traffic.
        if hold_s > 0:
            _log(f"Holding browser session open for {hold_s:.0f}s")
            page.wait_for_timeout(int(hold_s * 1000))

        browser.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--load-timeout", type=float, default=120.0)
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    parser.add_argument("--hold-seconds", type=float, default=45.0)
    args = parser.parse_args()
    return visit(
        url=args.url,
        load_timeout_s=args.load_timeout,
        ready_timeout_s=args.ready_timeout,
        hold_s=args.hold_seconds,
    )


if __name__ == "__main__":
    sys.exit(main())
