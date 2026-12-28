# /**************************************************************
#  * @name 공식 채용목록 동적 페이지 보조 수집기
#  * @file crawler/browser_fallback.py
#  * @version v01
#  * @description 정적 HTML 판독 실패 시 선택된 공식 채용 게시판을 실제 브라우저로 렌더링
#  * @author OpenAI ChatGPT
#  * @date 2026-12-28
#  * @Revisions
#  * - 현재 버전:
#  *   1) Playwright Chromium 재사용, 같은 도메인만, 로그인/우회 없음
#  *   2) 한정된 기업의 판독 실패에만 재시도, 상세 실패 원인 반환
#  *   3) 기존 공고 이력·종료 판정과 분리하여 검증되지 않은 0건 처리 금지
#  * - 이전 버전:
#  *   1) 최초 작성
#  **************************************************************/
"""Optional read-only Chromium fallback for JavaScript-rendered public careers listings."""
from __future__ import annotations

import logging
import os
import urllib.parse

LOG = logging.getLogger("robot_recruit.browser")
# Limit browser costs and avoid assuming generic corporate homepages are job boards.
BROWSER_ADAPTERS = {"daesung", "angel", "hl_imweb", "beyond_imweb",
                    "careers_team", "greeting", "ninehire", "curexo", "yujin"}
MAX_BROWSER_PAGES = 12


def allow_browser(company: dict, result_status: str, count: int) -> bool:
    return (os.environ.get("ROBOT_BROWSER_ENABLED", "0") == "1"
            and not count and result_status == "제한"
            and company.get("adapter") in BROWSER_ADAPTERS
            and (company.get("url") or "").startswith("https://")
            and company.get("monitor_status", "active") == "active")


class BrowserRenderer:
    """Read-only shared browser; no logins, proxy circumvention or forced certificate bypass."""

    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context = None
        self.started = False
        self.error = ""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.context:
            self.context.close()
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()
        self.context = self.browser = self.playwright = None

    def _start(self):
        if self.started:
            return bool(self.context)
        self.started = True
        try:
            from playwright.sync_api import sync_playwright
            self.playwright = sync_playwright().start()
            self.browser = self.playwright.chromium.launch(headless=True)
            self.context = self.browser.new_context(
                locale="ko-KR", ignore_https_errors=False,
                user_agent="RobotRecruitWatch/1.0 (public career pages)")
            return True
        except Exception as exc:
            self.error = "브라우저 실행 불가: " + type(exc).__name__
            LOG.warning("%s: %s", self.error, exc)
            self.close()
            return False

    def fetch_html(self, url: str, *, wait_for: str = "", timeout_ms: int = 18000):
        """Return rendered (HTML, actual URL, error); never silently assert completeness."""
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password):
            return "", "", "브라우저 수집 URL 보안 검사 실패"
        if not self._start():
            return "", "", self.error or "브라우저 초기화 실패"
        page = None
        try:
            page = self.context.new_page()
            response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            if response and response.status >= 400:
                return "", url, "브라우저 HTTP " + str(response.status)
            if wait_for:
                try:
                    page.locator(wait_for).first.wait_for(state="attached", timeout=10000)
                except Exception:
                    pass  # Partial list or explicit empty list; keep incomplete.
            else:
                page.wait_for_timeout(1200)
            target = urllib.parse.urlsplit(page.url)
            if target.scheme != "https" or target.hostname != parts.hostname:
                return "", "", "브라우저 리다이렉션 도메인 불일치"
            return page.content(), page.url, ""
        except Exception as exc:
            return "", "", "브라우저 판독 실패: " + type(exc).__name__
        finally:
            if page:
                page.close()
