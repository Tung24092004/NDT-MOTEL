"""Browser acceptance for the shared Phase 1 sidebar; run directly only."""

import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import NguoiThue


class SidebarPhase1VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        self.admin = User.objects.create_user(
            "phase1-admin",
            password="not-used",
            is_staff=True,
        )
        self.tenant_user = User.objects.create_user(
            "phase1-tenant",
            password="not-used",
        )
        NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguoi thue Phase 1",
            cccd="000000010301",
            so_dien_thoai="0900010301",
        )

    def _cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
        return page.evaluate(
            """() => {
                const rect = (element) => {
                    const value = element.getBoundingClientRect();
                    return {
                        left: value.left,
                        right: value.right,
                        top: value.top,
                        bottom: value.bottom,
                        width: value.width,
                        height: value.height,
                    };
                };
                const sidebar = document.getElementById('ndtSidebar');
                const links = [...sidebar.querySelectorAll('.ndt-side-link')];
                const labels = [...sidebar.querySelectorAll('.ndt-side-label')];
                const icons = [...sidebar.querySelectorAll('.ndt-side-link .ndt-side-icon')];
                const normalLink = sidebar.querySelector(
                    '.ndt-side-link:not(.is-active):not(.is-open)'
                ) || links[0];
                const activeLink = sidebar.querySelector(
                    '.ndt-side-link.is-active, .ndt-side-link.is-open'
                ) || links[0];
                const logo = sidebar.querySelector('.ndt-brand-emblem svg');
                const brandCopy = sidebar.querySelector('.ndt-shell-brand-copy');
                const footerIcon = sidebar.querySelector(
                    '.ndt-member-avatar, .ndt-guest-account-icon'
                );
                const collapsed = document.body.classList.contains(
                    'ndt-sidebar-collapsed'
                );
                return {
                    collapsed,
                    mobileOpen: document.body.classList.contains('ndt-mobile-nav-open'),
                    sidebar: rect(sidebar),
                    sidebarTransform: getComputedStyle(sidebar).transform,
                    bodyPaddingLeft: parseFloat(getComputedStyle(document.body).paddingLeft),
                    bodyOverflow: getComputedStyle(document.body).overflow,
                    documentWidth: document.documentElement.clientWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                    labelDisplays: labels.map((item) => getComputedStyle(item).display),
                    labelWidths: labels.map((item) => rect(item).width),
                    wrappedLabels: labels.filter((item) => {
                        const style = getComputedStyle(item);
                        return style.display !== 'none' &&
                            item.scrollHeight > parseFloat(style.lineHeight) * 1.35;
                    }).map((item) => item.textContent.trim()),
                    overflowingLabels: labels.filter((item) => {
                        const style = getComputedStyle(item);
                        return style.display !== 'none' &&
                            item.scrollWidth > item.clientWidth + 1;
                    }).map((item) => item.textContent.trim()),
                    linkHeights: links.map((item) => Math.round(rect(item).height)),
                    iconOffsets: icons.map((icon) => {
                        const link = icon.closest('.ndt-side-link');
                        return Math.abs(
                            (rect(link).left + rect(link).width / 2) -
                            (rect(icon).left + rect(icon).width / 2)
                        );
                    }),
                    logo: rect(logo),
                    logoPeak: getComputedStyle(
                        sidebar.querySelector('.ndt-logo-peak-left')
                    ).fill,
                    logoWave: getComputedStyle(
                        sidebar.querySelector('.ndt-logo-wave')
                    ).stroke,
                    brandCopyDisplay: getComputedStyle(brandCopy).display,
                    footerIconDisplay: footerIcon
                        ? getComputedStyle(footerIcon).display
                        : null,
                    toggleExpanded: document.getElementById(
                        'ndtSidebarCollapse'
                    ).getAttribute('aria-expanded'),
                    mobileExpanded: document.getElementById(
                        'ndtMobileMenu'
                    ).getAttribute('aria-expanded'),
                    activeCount: links.filter((item) =>
                        item.classList.contains('is-active')
                    ).length,
                    pillStyles: links.length ? {
                        fontSize: getComputedStyle(normalLink).fontSize,
                        fontWeight: getComputedStyle(normalLink).fontWeight,
                        iconSize: icons.length ? rect(icons[0]).width : null,
                        normalBackground: getComputedStyle(normalLink).backgroundColor,
                        normalBorderWidth: getComputedStyle(normalLink).borderWidth,
                        activeBorderRadius: getComputedStyle(activeLink).borderRadius,
                        minHeight: getComputedStyle(normalLink).minHeight,
                        height: rect(normalLink).height,
                        marginLeft: rect(normalLink).left - rect(sidebar).left,
                        marginRight: rect(sidebar).right - rect(normalLink).right,
                        sidebarWidth: rect(sidebar).width,
                    } : null,
                };
            }"""
        )

    def _exercise_panels(self, page, panel_ids, mobile, output=None, prefix=""):
        results = []
        for panel_id in panel_ids:
            if mobile and not page.locator("body").evaluate(
                "el => el.classList.contains('ndt-mobile-nav-open')"
            ):
                page.locator("#ndtMobileMenu").click()
            trigger = page.locator(f'[data-panel="{panel_id}"]').first
            trigger.click()
            page.wait_for_timeout(500)
            result = page.evaluate(
                """(panelId) => {
                    const panels = [...document.querySelectorAll('.ndt-flyout.is-open')];
                    const panel = document.querySelector(
                        `[data-panel-id="${panelId}"]`
                    );
                    const toggle = document.getElementById('ndtSidebarCollapse');
                    const brandMark = document.querySelector('.ndt-brand-emblem');
                    const brandName = document.querySelector('.ndt-shell-brand-copy strong');
                    const box = panel.getBoundingClientRect();
                    const brandMarkBox = brandMark.getBoundingClientRect();
                    const brandNameBox = brandName.getBoundingClientRect();
                    const isExposed = (element) => {
                        const rect = element.getBoundingClientRect();
                        const x = Math.min(innerWidth - 1, Math.max(0, rect.left + rect.width / 2));
                        const y = Math.min(innerHeight - 1, Math.max(0, rect.top + rect.height / 2));
                        return document.elementsFromPoint(x, y).some(
                            (candidate) => candidate === element || element.contains(candidate)
                        );
                    };
                    const emphasizedLinks = [...document.querySelectorAll(
                        '#ndtSidebar .ndt-side-link'
                    )].filter((link) => {
                        const background = getComputedStyle(link).backgroundColor;
                        return background !== 'rgba(0, 0, 0, 0)' &&
                            background !== 'transparent';
                    });
                    return {
                        openCount: panels.length,
                        expectedOpen: panel.classList.contains('is-open'),
                        triggerExpanded: document.querySelector(
                            `[data-panel="${panelId}"]`
                        ).getAttribute('aria-expanded'),
                        inViewport: box.left >= 0 && box.right <= innerWidth &&
                            box.top >= 0 && box.bottom <= innerHeight,
                        toggleAbovePanel: parseInt(getComputedStyle(toggle).zIndex, 10) >
                            parseInt(getComputedStyle(panel).zIndex, 10),
                        panelStyles: {
                            borderRadius: getComputedStyle(panel).borderRadius,
                            sidebarGap: box.left - document.getElementById(
                                'ndtSidebar'
                            ).getBoundingClientRect().right,
                            titleFontSize: getComputedStyle(
                                panel.querySelector('.ndt-flyout-head h2')
                            ).fontSize,
                            linkFontSize: getComputedStyle(
                                panel.querySelector(
                                    '.ndt-flyout-links strong, '
                                    + '.ndt-public-flyout-links strong, '
                                    + '.ndt-flyout-links a, '
                                    + '.ndt-public-flyout-link'
                                )
                            ).fontSize,
                        },
                        brandStyles: {
                            markDisplay: getComputedStyle(brandMark).display,
                            markOpacity: getComputedStyle(brandMark).opacity,
                            markVisibility: getComputedStyle(brandMark).visibility,
                            nameDisplay: getComputedStyle(brandName).display,
                            nameOpacity: getComputedStyle(brandName).opacity,
                            nameVisibility: getComputedStyle(brandName).visibility,
                            markExposed: isExposed(brandMark),
                            nameExposed: isExposed(brandName),
                            markTop: brandMarkBox.top,
                            markBottom: brandMarkBox.bottom,
                            nameTop: brandNameBox.top,
                            nameBottom: brandNameBox.bottom,
                            peakFill: getComputedStyle(
                                brandMark.querySelector('.ndt-logo-peak-left')
                            ).fill,
                            nameColor: getComputedStyle(brandName).color,
                        },
                        emphasizedLinkCount: emphasizedLinks.length,
                    };
                }""",
                panel_id,
            )
            result["panel"] = panel_id
            results.append({"panel": panel_id, **result})
            self.assertEqual(result["openCount"], 1, result)
            self.assertTrue(result["expectedOpen"], result)
            self.assertEqual(result["triggerExpanded"], "true", result)
            self.assertTrue(result["inViewport"], result)
            self.assertTrue(result["brandStyles"]["markExposed"], result)
            self.assertTrue(result["brandStyles"]["nameExposed"], result)
            self.assertGreaterEqual(result["brandStyles"]["markTop"], -1.5, result)
            self.assertGreater(result["brandStyles"]["markBottom"], 0, result)
            self.assertGreaterEqual(result["brandStyles"]["nameTop"], -1.5, result)
            self.assertGreater(result["brandStyles"]["nameBottom"], 0, result)
            self.assertNotIn(
                result["brandStyles"]["peakFill"],
                {"none", "transparent", "rgba(0, 0, 0, 0)"},
                result,
            )
            self.assertNotIn(
                result["brandStyles"]["nameColor"],
                {"transparent", "rgba(0, 0, 0, 0)"},
                result,
            )
            self.assertEqual(result["emphasizedLinkCount"], 1, result)
            if not mobile:
                self.assertTrue(result["toggleAbovePanel"], result)
            if output is not None:
                page.screenshot(
                    path=str(output / f"{prefix}_{panel_id}_open.png"),
                    full_page=False,
                )
            page.keyboard.press("Escape")
            page.wait_for_timeout(60)
            self.assertEqual(page.locator(".ndt-flyout.is-open").count(), 0)
            self.assertEqual(
                page.locator("#ndtSidebar .ndt-side-link.is-active").count(),
                1,
            )
        return results

    def test_sidebar_role_and_viewport_matrix(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "sidebar_readability_final_20261003_v4"
        )
        output.mkdir(parents=True, exist_ok=True)
        roles = [
            {
                "name": "guest",
                "path": reverse("home"),
                "cookie": None,
                "panels": ["public-discovery"],
            },
            {
                "name": "tenant",
                "path": reverse("tai_khoan"),
                "cookie": self._cookie(self.tenant_user),
                "panels": [
                    "tenant-booking",
                    "tenant-payment",
                    "tenant-stay",
                    "tenant-smart",
                    "tenant-support",
                    "account-panel",
                ],
            },
            {
                "name": "admin",
                "path": reverse("dashboard_admin"),
                "cookie": self._cookie(self.admin),
                "panels": [
                    "admin-operations",
                    "admin-finance",
                    "admin-service",
                    "admin-smart",
                    "admin-system",
                    "account-panel",
                ],
            },
        ]
        viewports = [
            (1440, 900),
            (1280, 600),
            (1024, 768),
            (768, 900),
            (390, 844),
        ]
        report = {"cases": [], "consoleErrors": []}
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=chrome,
                headless=True,
            )
            for role in roles:
                for width, height in viewports:
                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        device_scale_factor=1,
                    )
                    if role["cookie"]:
                        context.add_cookies(
                            [{
                                "name": settings.SESSION_COOKIE_NAME,
                                "value": role["cookie"],
                                "url": self.live_server_url,
                            }]
                        )
                    page = context.new_page()
                    errors = []
                    page.on(
                        "console",
                        lambda message, errors=errors: errors.append(message.text)
                        if message.type == "error"
                        else None,
                    )
                    page.on(
                        "pageerror",
                        lambda error, errors=errors: errors.append(str(error)),
                    )
                    page.goto(
                        self.live_server_url + role["path"],
                        wait_until="networkidle",
                    )
                    page.evaluate("localStorage.removeItem('ndtSidebarCollapsed')")
                    page.reload(wait_until="networkidle")
                    mobile = width <= 900
                    case = {
                        "role": role["name"],
                        "viewport": f"{width}x{height}",
                    }

                    if mobile:
                        closed = self._metrics(page)
                        page.screenshot(
                            path=str(output / f"{role['name']}_{width}_closed_readability_final.png"),
                            full_page=False,
                        )
                        self.assertLessEqual(closed["sidebar"]["right"], 1, closed)
                        self.assertEqual(closed["bodyPaddingLeft"], 0, closed)

                        page.locator("#ndtMobileMenu").click()
                        page.wait_for_timeout(120)
                        opened = self._metrics(page)
                        self.assertTrue(opened["mobileOpen"], opened)
                        self.assertEqual(opened["mobileExpanded"], "true", opened)
                        self.assertEqual(opened["bodyOverflow"], "hidden", opened)
                        self.assertTrue(all(x != "none" for x in opened["labelDisplays"]), opened)
                        self.assertEqual(opened["overflowingLabels"], [], opened)
                        self.assertEqual(opened["scrollWidth"], opened["documentWidth"], opened)
                        page.screenshot(
                            path=str(output / f"{role['name']}_{width}_open_readability_final.png"),
                            full_page=False,
                        )
                        case["panels"] = self._exercise_panels(
                            page,
                            role["panels"],
                            mobile=True,
                            output=output,
                            prefix=f"{role['name']}_{width}_readability_final",
                        )

                        page.locator("#ndtMobileMenu").click()
                        page.locator("#ndtSidebarMobileClose").click()
                        self.assertFalse(
                            page.locator("body").evaluate(
                                "el => el.classList.contains('ndt-mobile-nav-open')"
                            )
                        )
                        page.locator("#ndtMobileMenu").click()
                        page.keyboard.press("Escape")
                        self.assertFalse(
                            page.locator("body").evaluate(
                                "el => el.classList.contains('ndt-mobile-nav-open')"
                            )
                        )
                        page.locator("#ndtMobileMenu").click()
                        backdrop_target = page.evaluate(
                            """() => {
                                const target = document.elementFromPoint(
                                    innerWidth - 8,
                                    innerHeight / 2
                                );
                                const overlay = document.getElementById('ndtShellOverlay');
                                return {
                                    targetId: target ? target.id : null,
                                    targetTag: target ? target.tagName : null,
                                    targetClass: target ? target.className : null,
                                    overlayPointerEvents: getComputedStyle(overlay).pointerEvents,
                                    overlayVisibility: getComputedStyle(overlay).visibility,
                                    overlayOpacity: getComputedStyle(overlay).opacity,
                                    overlayZIndex: getComputedStyle(overlay).zIndex,
                                    overlayClass: overlay.className,
                                    bodyClass: document.body.className,
                                    overlayRect: overlay.getBoundingClientRect().toJSON(),
                                };
                            }"""
                        )
                        self.assertEqual(
                            backdrop_target["targetId"],
                            "ndtShellOverlay",
                            backdrop_target,
                        )
                        page.locator("#ndtShellOverlay").dispatch_event("click")
                        self.assertFalse(
                            page.locator("body").evaluate(
                                "el => el.classList.contains('ndt-mobile-nav-open')"
                            )
                        )
                        case["closed"] = closed
                        case["open"] = opened
                    else:
                        expanded = self._metrics(page)
                        self.assertFalse(expanded["collapsed"], expanded)
                        self.assertEqual(expanded["overflowingLabels"], [], expanded)
                        self.assertTrue(all(x != "none" for x in expanded["labelDisplays"]), expanded)
                        self.assertTrue(all(height >= 44 for height in expanded["linkHeights"]), expanded)
                        self.assertAlmostEqual(
                            expanded["bodyPaddingLeft"],
                            expanded["sidebar"]["width"],
                            delta=1,
                        )
                        self.assertEqual(expanded["scrollWidth"], expanded["documentWidth"], expanded)
                        self.assertGreater(expanded["activeCount"], 0, expanded)
                        page.screenshot(
                            path=str(output / f"{role['name']}_{width}_expanded_readability_final.png"),
                            full_page=False,
                        )
                        case["panels"] = self._exercise_panels(
                            page,
                            role["panels"],
                            mobile=False,
                            output=output,
                            prefix=f"{role['name']}_{width}_readability_final",
                        )

                        page.locator("#ndtSidebarCollapse").click()
                        page.wait_for_timeout(120)
                        collapsed = self._metrics(page)
                        self.assertTrue(collapsed["collapsed"], collapsed)
                        self.assertTrue(all(x == "none" for x in collapsed["labelDisplays"]), collapsed)
                        self.assertTrue(all(x == 0 for x in collapsed["labelWidths"]), collapsed)
                        self.assertEqual(collapsed["brandCopyDisplay"], "none", collapsed)
                        self.assertNotEqual(collapsed["footerIconDisplay"], "none", collapsed)
                        self.assertEqual(collapsed["toggleExpanded"], "false", collapsed)
                        self.assertTrue(all(x <= 1 for x in collapsed["iconOffsets"]), collapsed)
                        self.assertAlmostEqual(
                            collapsed["bodyPaddingLeft"],
                            collapsed["sidebar"]["width"],
                            delta=1,
                        )
                        self.assertEqual(collapsed["scrollWidth"], collapsed["documentWidth"], collapsed)
                        first_link = page.locator(".ndt-side-link").first
                        first_link.hover()
                        page.wait_for_timeout(80)
                        self.assertTrue(page.locator(".ndt-sidebar-tooltip.is-visible").is_visible())
                        self.assertEqual(
                            page.locator(".ndt-sidebar-tooltip").text_content().strip(),
                            first_link.get_attribute("data-tooltip"),
                        )
                        page.screenshot(
                            path=str(output / f"{role['name']}_{width}_collapsed_readability_final.png"),
                            full_page=False,
                        )
                        page.reload(wait_until="networkidle")
                        persisted = self._metrics(page)
                        self.assertTrue(persisted["collapsed"], persisted)
                        case["expanded"] = expanded
                        case["collapsed"] = collapsed
                        case["persisted"] = persisted["collapsed"]

                    case["logoColors"] = {
                        "peak": self._metrics(page)["logoPeak"],
                        "wave": self._metrics(page)["logoWave"],
                    }
                    case["consoleErrors"] = errors
                    report["consoleErrors"].extend(
                        f"{role['name']}:{width}:{error}" for error in errors
                    )
                    report["cases"].append(case)
                    context.close()
            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (output / "checkpoint.md").write_text(
            "# Sidebar readability QA - 2026-10-03\n\n"
            "Guest, Tenant and Admin validated at 1440, 1280, 1024, 768 and 390 px.\n",
            encoding="utf-8",
        )

        self.assertEqual(report["consoleErrors"], [], report["consoleErrors"])
        logo_colors = {json.dumps(case["logoColors"], sort_keys=True) for case in report["cases"]}
        self.assertEqual(len(logo_colors), 1, logo_colors)
