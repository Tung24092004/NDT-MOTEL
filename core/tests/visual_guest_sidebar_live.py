from pathlib import Path
import json
import os

from playwright.sync_api import sync_playwright


URL = "http://127.0.0.1:8000/#contact"
OUT = Path("docs/live-sidebar")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
ROOM_TEXT = "T\u00ecm ph\u00f2ng"
FEATURES_TEXT = "Ti\u1ec7n \u00edch & d\u1ecbch v\u1ee5"


def describe(locator):
    return locator.evaluate(
        """el => {
            const style = getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            const parent = el.parentElement;
            const parentStyle = getComputedStyle(parent);
            const parentRect = parent.getBoundingClientRect();
            return {
                outerHTML: el.outerHTML,
                parentOuterHTML: parent.outerHTML,
                visible: Boolean(rect.width && rect.height && style.visibility !== 'hidden'),
                element: {display: style.display, width: style.width, minHeight: style.minHeight,
                    clear: style.clear, whiteSpace: style.whiteSpace,
                    rect: {x: rect.x, y: rect.y, width: rect.width, height: rect.height}},
                parent: {tag: parent.tagName, className: parent.className,
                    display: parentStyle.display, width: parentStyle.width,
                    whiteSpace: parentStyle.whiteSpace,
                    rect: {x: parentRect.x, y: parentRect.y, width: parentRect.width, height: parentRect.height}},
            };
        }"""
    )


def flyout_exact_text(page, text):
    exact = page.get_by_text(text, exact=True)
    matches = []
    for index in range(exact.count()):
        node = exact.nth(index)
        if node.evaluate("el => Boolean(el.closest('#ndtPublicDiscoveryFlyout'))"):
            matches.append(node)
    assert len(matches) == 1, f"Expected one flyout node for {text!r}, found {len(matches)}"
    return matches[0], [describe(exact.nth(index)) for index in range(exact.count())]


def capture(page, name, phase):
    page.goto(URL, wait_until="networkidle")
    page.evaluate(
        """isMobile => {
            localStorage.setItem('ndtSidebarCollapsed', '0');
            document.body.classList.remove('ndt-sidebar-collapsed');
            document.body.classList.toggle('ndt-mobile-nav-open', isMobile);
            document.querySelector('.ndt-public-discovery-trigger').click();
        }""",
        name == "mobile",
    )
    page.wait_for_timeout(350)

    room, room_matches = flyout_exact_text(page, ROOM_TEXT)
    features, feature_matches = flyout_exact_text(page, FEATURES_TEXT)
    room_link = room.locator("xpath=ancestor::a[1]")
    features_link = features.locator("xpath=ancestor::a[1]")
    parent = room_link.locator("xpath=..")

    report = {
        "url": page.url,
        "viewport": page.viewport_size,
        "exactTextMatches": {ROOM_TEXT: room_matches, FEATURES_TEXT: feature_matches},
        "sidebarRoomTextNode": describe(room),
        "sidebarFeaturesTextNode": describe(features),
        "sidebarRoomLink": describe(room_link),
        "sidebarFeaturesLink": describe(features_link),
        "submenuParent": describe(parent),
        "document": page.evaluate("""() => ({
            clientWidth: document.documentElement.clientWidth,
            scrollWidth: document.documentElement.scrollWidth,
        })"""),
    }
    (OUT / f"{phase}-{name}.json").write_text(json.dumps(report, ensure_ascii=True, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    page.screenshot(path=str(OUT / f"{phase}-{name}.png"), full_page=False)
    return report


def main():
    phase = os.environ.get("SIDEBAR_CAPTURE_PHASE", "live-debug")
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        for name, viewport in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})):
            context = browser.new_context(viewport=viewport, device_scale_factor=1)
            page = context.new_page()
            cdp = context.new_cdp_session(page)
            cdp.send("Network.enable")
            cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
            capture(page, name, phase)
            context.close()
        browser.close()


if __name__ == "__main__":
    main()
