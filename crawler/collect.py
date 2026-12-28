# /**************************************************************
#  * @name 국내 로봇기업 채용 자동수집기
#  * @file crawler/collect.py
#  * @version v20
#  * @description 공식 채용페이지/공개 공고 피드 수집, 신규·진행·마감 판정, 기업별 검사 기록
#  * @author OpenAI ChatGPT
#  * @date 2026-11-03
#  * @Revisions
#  * - 현재 버전:
#  *   1) 관리 페이지가 저장한 기업/포털 설정과 패스·관리 제외 상태 반영
#  *   1) 트위니 공식 GreetingHR 수집기 재사용 및 사람인 채용목록 대체 연결
#  *   1) 큐렉소 공식 채용 목록 UUID 전용 판독·엔젤로보틱스 공식 페이지 탐색 및 2페이지 수집
#  *   2) 공식 공고 총건수 대비 부분 수집 감지·두산 실제 채용 목록 URL 연결
#  *   1) 에스피지·큐렉소 공식 채용 URL 수정, 유진로봇 등 8개 기업별 채용목록 보강
#  *   1) 7개 채용검색 사이트(리멤버·원티드·잡플래닛 추가) 공개 검색 색인 지원
#  *   2) 공식 채용 URL·기업 홈페이지·외부 채용목록 구분, 접근 문제를 화면에 전달
#  *   1) 로봇 관련 상장기업 10개와 HL로보틱스 추가(총 52개)
#  *   1) 잡코리아 공고 상세 공개페이지 마감 여부 확인 및 오래된 공고 기본목록 제외
#  *   1) 폐업 이력이 확인된 플로틱 제외, 채용 중인 네이버 투자 기업 엔닷라이트 대체
#  *   1) 41개 로봇기업 확장: 중견·대기업 투자 대상 및 검증 출처 전달
#  *   1) 등록 기업 × 7개 채용사이트에서 기업명 기본 검색과 유지보수 직무 검색 병행
#  *   2) 필드엔지니어/Field Engineer 등 12개 검색어 추가, 중복/오인 방지 유지
#  *   1) LinkedIn 색인 공고 링크 및 기업별 직접 검색 추가
#  *   1) v03: 채용전문사이트 후보 및 승인 API 연동, 목록 가독성·정렬·수집 오류 확인
#  *   1) 등록 기업 모니터링 및 출처별 신뢰도/수집 상태 분리
#  *   2) 최초 스냅샷은 신규로 오판하지 않고 검증된 소스에만 종료 처리
#  * - 이전 버전:
#  *   1) 최초 작성
#  **************************************************************/
"""Conservative public career page monitor; no login, captcha bypass, or fictitious jobs."""
from __future__ import annotations

import argparse
import email.utils
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "docs/data/jobs.json"
ROSTER_FILE = ROOT / "companies.json"
KST = timezone(timedelta(hours=9))
USER_AGENT = "RobotRecruitWatch/1.0 (public career pages; daily scheduled check; no authentication)"
LOG = logging.getLogger("robot_recruit")
VALID_SCHEMES = {"https", "http"}
MAX_JOBS_PER_SOURCE = 90
FIND_PATTERNS = {
    "ninehire": ["a[href*='/job_posting/']", "a[href*='/jobs/']"],
    "greeting": ["a[href*='/ko/o/']", "a[href*='/o/']", "a[href*='/ko/job/']", "a[href*='/job/']", "a[href*='/jobs/']"],
    "rainbow": ["a[href*='uid='][href*='mod=document']"],
    "angel": ["a[href*='/recruit/notice/']"],
    "curexo": ["a[href]"],
    "yujin": ["a[href*='/company/recruit/']"],
}
ROLE_RULES = [
    ("유지보수·CS", r"유지\s*보수|A\s*/\s*S|\bCS\b|C/S|서비스\s*엔지니어|\bFAE\b|\bMRO\b|설비\s*보전|field engineer|field service|service engineer|solution engineer|필드\s*엔지니어|필드\s*서비스\s*엔지니어|고객\s*지원|기술\s*지원|technical support|customer success|설치.?시운전|현장.?엔지니어|현장\s*운영"),
    ("SI·자동화", r"\bSI\b|시스템통합|자동화|인티그레이션|system integration|commissioning|application engineer|field project manager|field software|프로젝트.?PM|PLC|공정설계"),
    ("영업·사업", r"영업|business development|account manager|sales|마케팅|marketing|product manager|사업개발|해외사업|regional business"),
    ("SW·AI", r"소프트웨어|software|\bSW\b|\bAI\b|인공지능|알고리즘|\bROS\b|\bSLAM\b|모션.?제어|로봇\s*제어|motion planning|백엔드|backend|frontend|프론트엔드|C\+\+|navigation|vision|ML engineer|machine learning"),
    ("생산·품질", r"생산|구매|\bSCM\b|품질|\bQA\b|\bQC\b|manufacturing|quality|supply|procurement|검사"),
    ("HW·기구", r"하드웨어|hardware|\bHW\b|기구|전장|회로|전기|기계|firmware|펌웨어|mechanical|electronics|actuator|액추에이터"),
    ("관리·기타", r"경영|재무|인사|회계|accounting|기획|legal|법무|\bHR\b|총무|전략|\bIR\b|IT manager|counsel"),
]
REGIONS = [
    ("서울",r"서울|마곡|강서구|강남|구로|성수|seoul"),
    ("경기",r"경기|분당|판교|용인|성남|수원|광교|하남|화성|평택|안산|시흥|gyeonggi|pangyo"),
    ("인천",r"인천|송도|incheon"),
    ("대전",r"대전|유성|daejeon"),
    ("세종",r"세종|sejong"),
    ("대구",r"대구|현풍|달성|daegu"),
    ("부산",r"부산|busan"),
    ("경남",r"창원|경남|김해|changwon"),
    ("충청",r"충북|충남|천안|청주|아산|음성"),
    ("전라",r"전북|전남|광주|전주|광양|군산|gwangju"),
    ("경북",r"경북|구미|포항|경주"),
    ("제주",r"제주|jeju"),
    ("강원",r"강원|춘천|원주|강릉|gangwon"),
    ("울산",r"울산|ulsan"),
    ("해외",r"미국|일본|독일|싱가포르|아일랜드|베트남|중국|인도|대만|영국|캐나다|프랑스|호주|usa|japan|singapore|ireland|vietnam|china|taiwan|india|germany|canada|australia|tokyo|dublin|hanoi|xiamen"),
]
HIRE_HINT = re.compile(r"채용|모집|인재|엔지니어|개발자|연구원|설계|manager|engineer|developer|직무|인턴|담당|specialist|intern|품질|영업|기술지원|연구|기획|서비스|로봇|\bCS\b", re.I)
NOT_JOB = re.compile(r"채용공고$|채용정보$|채용안내$|공지사항|채용절차|FAQ|privacy|career$|recruit$|지원방법|접수방법|기업문화|회원가입|로그인|목록|더보기|홈페이지|인재풀 등록$|전체 공고|기업\s*정보|회사\s*소개|직원\s*수|복리\s*후생|교육\s*참여자", re.I)
NO_OPENINGS = re.compile(r"(현재|진행.?중인|등록된).{0,12}(채용|공고).{0,15}(없|0건)|no (open|available|current) (positions|jobs|openings)", re.I)
DATE_RX = re.compile(r"(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})")
PORTAL_SITES_FILE = ROOT / "job_portals.json"
DEFAULT_PORTALS = [
    {"id":"jobkorea","name":"잡코리아","url":"https://www.jobkorea.co.kr"},
    {"id":"saramin","name":"사람인","url":"https://www.saramin.co.kr"},
    {"id":"incruit","name":"인크루트","url":"https://search.incruit.com"},
    {"id":"linkedin","name":"LinkedIn","url":"https://www.linkedin.com"},
    {"id":"remember","name":"리멤버","url":"https://career.rememberapp.co.kr"},
    {"id":"wanted","name":"원티드","url":"https://www.wanted.co.kr"},
    {"id":"jobplanet","name":"잡플래닛","url":"https://www.jobplanet.co.kr"},
]


def load_portal_config(path: Path = PORTAL_SITES_FILE) -> list[dict]:
    try:
        entries=json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entries,list):raise ValueError("portal configuration must be a JSON list")
    except FileNotFoundError:
        entries=DEFAULT_PORTALS
    result=[];names=set()
    for site in entries:
        if not isinstance(site,dict) or site.get("monitor_status") in ("deleted","pass"):
            continue
        name=str(site.get("name") or "").strip()
        address=str(site.get("url") or "").strip()
        try:
            u=urllib.parse.urlsplit(address)
            valid=u.scheme=="https" and bool(u.hostname) and not u.username and not u.password
        except ValueError:
            valid=False
        if not valid or not name or name in names:
            LOG.warning("Ignoring invalid or duplicated job portal: %s",name)
            continue
        names.add(name)
        result.append({"id":site.get("id",""),"name":name,"url":address})
    return result


PORTAL_CONFIG = load_portal_config()
def portal_domain(site: dict) -> str:
    host=urllib.parse.urlsplit(site["url"]).hostname.lower()
    if site["name"]=="인크루트" and host=="search.incruit.com":
        return "incruit.com"
    return host.removeprefix("www.")


BOARD_SITES = {p["name"]:portal_domain(p) for p in PORTAL_CONFIG}
# Extra search terms supplement (never replace) the existing broad company search.
# One grouped role query per company/platform limits extra search-index requests.
SERVICE_SEARCH_TERMS = (
    "필드엔지니어", "Field Engineer",
    "필드서비스엔지니어", "Field Service Engineer",
    "유지보수", "Maintenance",
    "서비스엔지니어", "Service Engineer",
    "기술지원", "Technical Support",
    "A/S", "CS Engineer",
)
SERVICE_ROLE_RX = re.compile(
    r"필드\s*엔지니어|필드\s*서비스\s*엔지니어|유지\s*보수|서비스\s*엔지니어|"
    r"기술\s*지원|A\s*/\s*S|\bfield\s+(?:service\s+)?engineer\b|"
    r"\bfield\s+service\b|\bmaintenance\b|\bservice\s+engineer\b|"
    r"\btechnical\s+support\b|\bCS\s+engineer\b",
    re.I,
)


VERIFIED_SOURCES = {"official", "platform_api"}
COMPANY_BOARD_FILE = ROOT / 'board_company_pages.json'
RSS_HOSTS = tuple(set(BOARD_SITES.values())) + ("career.greetinghr.com", "ninehire.site", "breezy.hr", "recruit.hd.com", "career.doosan.com", "hanwhain.com", "rainbow-robotics.com", "yujinrobot.com", "angel-robotics.com")


def iso_now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def tidy(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def safe_link(url: str) -> bool:
    try:
        u = urllib.parse.urlparse(url)
        return u.scheme.lower() in VALID_SCHEMES and bool(u.hostname) and not u.username and not u.password
    except Exception:
        return False


def host_allowed(url: str, allowed: tuple[str, ...]) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == domain or host.endswith("." + domain) for domain in allowed)


def classify_roles(text: str) -> list[str]:
    """Keep all matching roles; one posting still counts as one job."""
    return [name for name, rx in ROLE_RULES if re.search(rx, text or "", re.I)] or ["기타"]


def classify_role(text: str) -> str:
    return classify_roles(text)[0]


def classify_region(text: str) -> str:
    for name, rx in REGIONS:
        if re.search(rx, text or "", re.I):
            return name
    return "미상"


# Worksite country, not company headquarters or job-title keywords. Uncertain locations remain unknown.
DOMESTIC_COUNTRY = re.compile(r"(?:\b(?:KR|KOR|Korea|South Korea|Republic of Korea)\b|대한민국|한국|서울|경기|인천|대전|세종|대구|부산|울산|광주|제주|강원|충북|충남|전북|전남|경북|경남|수원|용인|성남|판교|화성|포항|창원|청주|천안|안산|하남|마곡|송도|seoul|incheon|suwon|daejeon|busan|daegu|gyeonggi|pangyo|jeju)", re.I)
OVERSEAS_COUNTRY = re.compile(r"(?:\b(?:US|USA|IE|JP|CN|VN|TW|SG|IN|GB|UK|DE|FR|CA|AU|JPN|CHN|SGP|Vietnam|Ireland|Japan|China|Taiwan|Singapore|Germany|France|Canada|Australia|India)\b|미국|일본|중국|베트남|아일랜드|대만|싱가포르|독일|프랑스|캐나다|호주|영국|tokyo|dublin|hanoi|xiamen|san francisco|sunnyvale|boston|new york|london)", re.I)


def classify_work_scope(location: str, region: str = "미상") -> str:
    """국내 / 해외 / 미상. 직무 제목(예: 해외영업)으로 해외 근무를 추정하지 않음."""
    location = tidy(location)
    if location in ("", "미상", "원격", "Remote", "remote"):
        return "국내" if region not in ("미상", "해외") else "미상"
    if OVERSEAS_COUNTRY.search(location):
        return "해외"
    if DOMESTIC_COUNTRY.search(location):
        return "국내"
    return "국내" if region not in ("미상", "해외") else ("해외" if region == "해외" else "미상")


def normalized_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(p.query, keep_blank_values=False)
    relevant = sorted((k, v) for k, v in q if k.lower() not in (
        "utm_source","utm_campaign","utm_medium","utm_term","utm_content",
        "fbclid","gclid","ref","pagegbn","sc","oem_code","view_type","adscategoryitem"
    ))
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", urllib.parse.urlencode(relevant), ""))


def job_key(company_id: str, link: str) -> str:
    return hashlib.sha256((company_id + "|" + normalized_url(link)).encode()).hexdigest()[:20]


def parse_deadline(text: str) -> str | None:
    # Only parse explicit end-date signals; dates without context are never deadlines.
    match = re.search(r"(?:마감일|접수마감|제출기한|접수기간|~|D-\d+).{0,100}", text or "", re.I)
    if not match:
        return None
    candidates = list(DATE_RX.finditer(match.group(0)))
    if not candidates:
        return None
    m = candidates[-1]
    try:
        return datetime(*map(int, m.groups())).date().isoformat()
    except ValueError:
        return None


def base_job(company: dict, title: str, url: str, *, location: str = "", detail: str = "", deadline: str | None = None, reliability: str = "official") -> dict:
    title = tidy(title)[:150]
    location = tidy(location)[:100]
    return {
        "id": job_key(company["id"], url), "company_id": company["id"], "company": company["name"],
        "title": title, "url": url, "location": location or "미상",
        "region": classify_region(location or detail), "work_scope": classify_work_scope(location, classify_region(location)), "role": classify_role(title), "role_tags": classify_roles(title),
        "career": "신입·경력" if re.search("신입.*경력|경력.*무관|무관", title+detail, re.I) else ("경력" if re.search("경력|senior|experienced",title+detail,re.I) else ("신입" if re.search("신입|intern|인턴",title+detail,re.I) else "미상")),
        "deadline": deadline or parse_deadline(detail), "verification": reliability,
        "source": "공식 채용페이지" if reliability == "official" else "검색 후보", "other_sources": [],
        "first_seen": None, "last_seen": None, "status": "진행", "new": False, "missing_streak": 0,
    }


def fetch(session: requests.Session, url: str) -> requests.Response:
    if not safe_link(url):
        raise ValueError("접속 URL 형식 오류")
    r = session.get(url, timeout=(7, 22), allow_redirects=True)
    if r.status_code in (429, 503):
        # Respect a short server Retry-After; do not bypass long rate limits.
        retry_header = tidy(r.headers.get("Retry-After", ""))
        delay = min(7, max(2, int(retry_header))) if retry_header.isdecimal() and int(retry_header) <= 7 else 0
        if delay:
            time.sleep(delay)
            r = session.get(url, timeout=(7, 22), allow_redirects=True)
    r.raise_for_status()
    if not safe_link(r.url):
        raise ValueError("응답 URL 형식 오류")
    return r


def collect_jsonld(soup: BeautifulSoup, company: dict, base_url: str) -> list[dict]:
    result = []
    for sc in soup.select('script[type="application/ld+json"]'):
        try:
            root = json.loads(sc.string or sc.get_text())
        except (ValueError, TypeError):
            continue
        stack = [root]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                stack.extend([v for k, v in item.items() if k == "@graph"])
                types = item.get("@type", [])
                if "JobPosting" not in ([types] if isinstance(types, str) else types):
                    continue
                org = item.get("hiringOrganization") or {}
                orgname = org.get("name", "") if isinstance(org, dict) else ""
                if orgname and company["name"].replace(" ", "").lower() not in str(orgname).replace(" ", "").lower():
                    # Group-company naming may differ, but avoid cross-company attribution.
                    continue
                url = urllib.parse.urljoin(base_url, item.get("url", ""))
                if not safe_link(url):
                    continue
                place = item.get("jobLocation") or ""
                if isinstance(place, list): place = place[0] if place else ""
                if isinstance(place, dict):
                    addr = place.get("address", {})
                    place = " ".join(str(addr.get(k,"")) for k in ("addressRegion","addressLocality")) if isinstance(addr, dict) else str(addr)
                valid_through = item.get("validThrough", "")
                deadline = str(valid_through)[:10] if re.match(r"^20\d\d-\d\d-\d\d",str(valid_through)) else None
                result.append(base_job(company, item.get("title", ""), url, location=str(place), deadline=deadline, detail=tidy(BeautifulSoup(item.get("description", ""), "html.parser").get_text(" "))))
    return [j for j in result if j["title"]]


def anchor_title(a) -> str:
    for sel in ("h1","h2","h3","h4",".title",".job-title","[class*='title']"):
        elem = a.select_one(sel)
        if elem:
            title = tidy(elem.get_text(" ",strip=True))
            if title: return title
    for attr in ("title","aria-label"):
        if a.get(attr): return tidy(a[attr])
    text = tidy(a.get_text(" ", strip=True))
    # For cards with metadata, prefer first meaningful line.
    lines = [tidy(x) for x in a.stripped_strings]
    lines = [x for x in lines if len(x) > 3 and x not in ("채용 시 마감","정규직","계약직","신입","경력")]
    return (lines[0] if lines else text)[:120]


def parse_listing(company: dict, html: str, base_url: str) -> tuple[list[dict], bool]:
    soup = BeautifulSoup(html, "html.parser")
    structured = collect_jsonld(soup, company, base_url)
    found = {j["id"]: j for j in structured}
    adapter = company["adapter"]
    base_hostname = (urllib.parse.urlparse(base_url).hostname or "").lower()
    for css in FIND_PATTERNS.get(adapter, []):
        for a in soup.select(css):
            href = urllib.parse.urljoin(base_url, a.get("href", ""))
            if not safe_link(href) or (urllib.parse.urlparse(href).hostname or "").lower() != base_hostname:
                continue
            if adapter == "angel" and not re.search(r"/notice/\d+(?:/|\?|$)",href):
                continue
            if adapter == "curexo":
                # Oopy/Notion has many UUID pages (about/FAQ); require job-list
                # context and a job-like title rather than treating every UUID as a vacancy.
                if not re.fullmatch(r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/?",
                                    urllib.parse.urlsplit(href).path, re.I):
                    continue
            if adapter == "yujin" and any(x in href for x in ("/author/", "/page/", "/category/")):
                continue
            if adapter == "yujin" and urllib.parse.urlsplit(href).path.rstrip("/") == "/company/recruit":
                continue
            title = anchor_title(a)
            if adapter == "angel":
                fragments = [tidy(x) for x in a.stripped_strings]
                candidates = [x for x in fragments if len(x) > 8 and not re.search(r"채용 시 마감|플래닛|조회수|^.+Team$", x, re.I)]
                if candidates:
                    title = max(candidates, key=len)[:115]
            if (not HIRE_HINT.search(title) and not (adapter in ("angel","greeting") and len(title)>8)
                and not (adapter=="curexo" and re.search(r"의료(기기|로봇)|개발|마케팅|영업|기술|연구", title))) or NOT_JOB.search(title):
                continue
            if adapter == "curexo":
                # Reject navigation cards such as "큐렉소 소개", FAQ and other pages.
                if not re.search(r"의료(기기|로봇)|개발|마케팅|영업|기술|연구|설계|엔지니어", title):
                    continue
            parent = a.find_parent(["article","li","section"]) or a.parent
            context = tidy(parent.get_text(" ",strip=True))[:400] if parent else title
            if len(title)>115 and context:
                # Avoid cards that collapse all metadata into a title.
                title = title[:115]
            job = base_job(company, title, href, detail=context)
            # Public career list explicitly labels these as actively recruiting.
            if adapter == "curexo" and "채용 중" not in soup.get_text(" ",strip=True):
                job["verification"]="official_unverified"
                job["status"]="확인필요"
            # Archive-style boards can retain old posts for years; do not call them active.
            if adapter == "yujin" or (adapter == "rainbow" and not re.search(r"채용중|상시채용", context)):
                job["verification"] = "official_unverified"
                job["status"] = "확인필요"
            found[job["id"]] = job
    return list(found.values())[:MAX_JOBS_PER_SOURCE], bool(NO_OPENINGS.search(soup.get_text(" ",strip=True)))


def parse_breezy(company: dict, payload) -> list[dict]:
    if not isinstance(payload, list):
        raise ValueError("Breezy 공개 피드의 데이터 형식이 변경되었습니다")
    out = []
    for p in payload[:MAX_JOBS_PER_SOURCE]:
        if not isinstance(p, dict): continue
        title = p.get("name") or p.get("title") or ""
        url = p.get("url") or p.get("link") or ""
        if not safe_link(str(url)):
            slug = p.get("friendly_id") or p.get("id")
            if slug: url = company["url"].rstrip("/") + "/p/" + str(slug)
        if not title or not safe_link(str(url)): continue
        loc = p.get("location") or {}
        if isinstance(loc, dict):
            parts = []
            for key in ("name", "city", "country"):
                val = loc.get(key) or ""
                if isinstance(val, dict): val = val.get("name") or val.get("id") or ""
                val = tidy(val)
                if val and not any(val.lower() in x.lower() for x in parts): parts.append(val)
            loc = " / ".join(parts)
        j = base_job(company, title, url, location=str(loc), detail=str(p.get("department", "")))
        out.append(j)
    return out



def parse_public_imweb_board(company: dict, html: str, base_url: str) -> tuple[list[dict], list[str]]:
    """Extract *individual* public jobs from two verified Imweb-like career boards.

    Neither site guarantees that all listed jobs are currently accepting applications.
    Unmarked posts are therefore official but need verification (never auto-close on
    absence). Only links present on the current page are accepted; no guessed IDs.
    """
    soup = BeautifulSoup(html, "html.parser")
    host = (urllib.parse.urlsplit(base_url).hostname or "").lower()
    adapter = company.get("adapter", "")
    if adapter not in ("hl_imweb", "beyond_imweb"):
        return [], []
    out = {}
    page_links = set()
    for a in soup.select("a[href]"):
        href = urllib.parse.urljoin(base_url, a.get("href", ""))
        if not safe_link(href):
            continue
        parts = urllib.parse.urlsplit(href)
        if (parts.hostname or "").lower() != host:
            continue
        query = urllib.parse.parse_qs(parts.query)
        if adapter == "hl_imweb":
            if parts.path.rstrip("/") != "/careers":
                continue
            if "idx" not in query:
                if "page" in query and any(v.isdecimal() for v in query["page"]):
                    page_links.add(href)
                continue
            if len(query["idx"]) != 1 or not query["idx"][0].isdecimal():
                continue
            url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, "/careers/",
                                           "idx=" + query["idx"][0] + "&bmode=view", ""))
        else:
            if not re.fullmatch(r"/\d{1,6}/?", parts.path) or parts.query:
                continue
            url = urllib.parse.urlunsplit((parts.scheme, parts.netloc,
                                           parts.path.rstrip("/"), "", ""))
        parent = a.find_parent(["tr", "article", "li"]) or a.parent
        label = anchor_title(a)
        context = tidy(parent.get_text(" ", strip=True))[:350] if parent else label
        if adapter == "beyond_imweb" and len(label) < 5:
            # Publicly verified numbered job pages; used only if the list links them.
            known = {"/58": "로봇/SW 엔지니어 (석박사 연구원)",
                     "/59": "SW Engineer", "/60": "Robotics/Mechanical Engineer"}
            label = known.get(parts.path.rstrip("/"), label)
        if not HIRE_HINT.search(label):
            # Board link may have a generic 'view' label with the title in its row.
            label = next((tidy(x.get_text(" ", strip=True)) for x in
                          parent.select("h3,h4,.title,.subject") if HIRE_HINT.search(x.get_text(" ",strip=True))), label) if parent else label
        if not HIRE_HINT.search(label) or NOT_JOB.search(label):
            continue
        if re.search(r"마감|종료|closed", context, re.I) and not re.search(r"접수중|모집중", context):
            continue
        job = base_job(company, label[:115], url, detail=context)
        if not re.search(r"접수\s*중|모집\s*중|채용\s*중", context):
            job["verification"] = "official_unverified"
            job["status"] = "확인필요"
        out[job["id"]] = job
    # Page links are candidates for additional discovery, never proof of completeness.
    return list(out.values())[:MAX_JOBS_PER_SOURCE], sorted(page_links)


def scrape_public_imweb(session: requests.Session, company: dict, response: requests.Response) -> tuple[list[dict], str, str, bool]:
    jobs, page_links = parse_public_imweb_board(company, response.text, response.url)
    # HL's archived public board has pagination; sample linked pages conservatively.
    # Even after successful fetches, do not assert that we inspected every page.
    if company.get("adapter") == "hl_imweb":
        for link in page_links[:6]:
            try:
                more = fetch(session, link)
                extra, _ = parse_public_imweb_board(company, more.text, more.url)
                jobs = list({j["id"]: j for j in jobs + extra}.values())[:MAX_JOBS_PER_SOURCE]
            except (requests.RequestException, ValueError):
                LOG.warning("Partial HL Robotics careers pagination: %s", link)
    if jobs:
        return jobs, "제한", f"공식 채용 게시글 {len(jobs)}건 판독 · 접수 여부/전체 페이지 추가 확인 필요", False
    return [], "제한", "공식 채용 게시판 접속 · 채용글 자동 판독 0건(채용 없음으로 확정 불가)", False


def parse_careers_team_listing(company: dict, html: str, base_url: str) -> tuple[list[dict], bool]:
    """Read visible careers.team listings only; a JS shell is not a proven empty board."""
    soup = BeautifulSoup(html, "html.parser")
    visible = tidy(soup.get_text(" ", strip=True))
    if re.search(r"There are currently no open job vacancies|현재 진행 중인 채용 공고가 없습니다", visible, re.I):
        return [], True
    found = {}
    host = (urllib.parse.urlsplit(base_url).hostname or "").lower()
    for a in soup.select("a[href]"):
        url = urllib.parse.urljoin(base_url, a["href"])
        parts = urllib.parse.urlsplit(url)
        if parts.hostname != host or not re.search(r"/job-descriptions/[^/?#]+", parts.path):
            continue
        title = anchor_title(a)
        if len(title) < 5 or NOT_JOB.search(title):
            continue
        job = base_job(company, title, url)
        # Publicly rendered descriptions may be archives; status still needs evidence.
        job["verification"] = "official_unverified"
        job["status"] = "확인필요"
        found[job["id"]] = job
    return list(found.values())[:MAX_JOBS_PER_SOURCE], False


def parse_daesung_robotics_listing(company: dict, html: str, base_url: str) -> list[dict]:
    """Extract only Daesung Industrial A&A robotics posts from the group's mixed board.

    A company-wide board also includes unrelated Daesung affiliates and teams.
    Treat a visible listing as an official job lead, but never infer that a
    missing listing is closed: results can be partial or client-rendered.
    """
    soup = BeautifulSoup(html, "html.parser")
    host = (urllib.parse.urlsplit(base_url).hostname or "").lower()
    results = {}
    for a in soup.select('a[href]'):
        target = urllib.parse.urljoin(base_url, a.get("href", ""))
        parsed = urllib.parse.urlsplit(target)
        if (parsed.scheme != "https" or (parsed.hostname or "").lower() != host
                or not re.fullmatch(r"/Recruit/Posting-view/\d+", parsed.path, re.I)):
            continue
        title = anchor_title(a)
        if "대성산업" not in title or not re.search(
                r"로보틱스|서비스\s*로봇|산업용\s*로봇|자율주행\s*로봇|\bAMR\b", title, re.I):
            continue
        container = a.find_parent(["li", "article", "tr"]) or a.parent
        context = tidy(container.get_text(" ", strip=True)) if container else title
        deadline = parse_deadline(context)
        # Explicit old deadlines are not current vacancies. Ignore them without
        # treating a previously seen listing as definitively closed.
        if deadline and deadline < datetime.now(KST).date().isoformat():
            continue
        job = base_job(company, title, target, detail=context[:500], deadline=deadline)
        # 'D-N' on the matching listing and a nonexpired closing date support
        # currently open status. Otherwise preserve a manual-verification flag.
        if not (deadline and re.search(r"\bD-\d+\b", context, re.I)
                and deadline >= datetime.now(KST).date().isoformat()):
            job["verification"] = "official_unverified"
            job["status"] = "확인필요"
        job["source"] = "공식 채용페이지"
        results[job["id"]] = job
    return list(results.values())[:MAX_JOBS_PER_SOURCE]


def scrape_official(session: requests.Session, company: dict) -> tuple[list[dict], str, str, bool]:
    adapter, url = company.get("adapter", "search"), company.get("url")
    if not url:
        return [], "미설정", "확인된 공식 채용 링크 미설정", False
    try:
        if adapter == "breezy":
            api = company["url"].rstrip("/") + "/json"
            response = fetch(session, api)
            data = parse_breezy(company, response.json())
            return data, "성공", "공개 공고 JSON 확인", True
        response = fetch(session, url)
        if adapter == "daesung":
            posts = parse_daesung_robotics_listing(company, response.text, response.url)
            if posts:
                return posts, "제한", f"대성산업 로봇 관련 공식 게시글 {len(posts)}건 판독 · 전체 목록 검증 필요", False
            return [], "제한", "대성산업 채용목록 접속 · 로봇 관련 공고 자동 판독 0건(확정 불가)", False
        if adapter in ("hl_imweb", "beyond_imweb"):
            return scrape_public_imweb(session, company, response)
        if adapter == "careers_team":
            postings, definitive_empty = parse_careers_team_listing(company, response.text, response.url)
            if postings or definitive_empty:
                return postings, "성공" if definitive_empty else "제한", (
                    "공식 목록 공고 0건 명시" if definitive_empty else
                    f"공식 채용글 {len(postings)}건 판독 · 접수 여부 확인 필요"), definitive_empty
            return [], "제한", "채용목록 동적 렌더링 등으로 판독 불가", False
        if adapter in FIND_PATTERNS:
            jobs, definitive_empty = parse_listing(company, response.text, response.url)
            if adapter == "angel" and jobs:
                # Angel Robotics publicly paginates its *open positions* (10/page).
                # Do not report "complete" if a page failed or total > collected.
                total = re.search(r"총\s*(\d{1,3})\s*건의\s*공고가\s*진행중", BeautifulSoup(response.text,"html.parser").get_text(" ",strip=True))
                expected = int(total.group(1)) if total else 0
                page_urls = set()
                for a in BeautifulSoup(response.text,"html.parser").select("a[href]"):
                    candidate = urllib.parse.urljoin(response.url,a.get("href",""))
                    p = urllib.parse.urlsplit(candidate)
                    if (p.scheme=="https" and p.hostname==urllib.parse.urlsplit(response.url).hostname
                        and p.path.rstrip("/")=="/ko/recruit/notice" and
                        re.search(r"(?:^|&)page=\d+(?:&|$)",p.query)):
                        page_urls.add(candidate)
                if expected and len(jobs)<expected:
                    if not page_urls:  # Public site exposes the second page as ?page=2.
                        page_urls.add(urllib.parse.urljoin(response.url,"/ko/recruit/notice?page=2"))
                    for page in sorted(page_urls)[:4]:
                        if len(jobs)>=expected: break
                        try:
                            more = fetch(session,page)
                            new_jobs,_=parse_listing(company,more.text,more.url)
                            jobs=list({j["id"]:j for j in jobs+new_jobs}.values())
                        except requests.RequestException as exc:
                            LOG.info("Angel Robotics pagination partial: %s",type(exc).__name__)
                if expected and len(jobs)<expected:
                    return jobs,"제한",f"공식 공고 {len(jobs)}/{expected}건 부분 수집 · 다른 페이지 확인 필요",False
            if jobs or definitive_empty:
                # An explicit "no openings" banner is the only safe zero count.
                return jobs, "성공", "공식 목록 공고 판독" if jobs else "공식 목록 공고 0건 명시", True
            return [], "제한", "사이트 접속 성공 · 공고 자동 판독 불가", False
        # These URLs are valid sources but are not assumed to offer a machine-readable listing.
        jobs = collect_jsonld(BeautifulSoup(response.text, "html.parser"), company, response.url)
        if jobs:
            return jobs, "성공", "JobPosting 구조화 데이터 판독", True
        return [], "제한", "사이트 접속 성공 · 기업별 목록 수집 규칙 추가 필요", False
    except requests.exceptions.SSLError as e:
        # Certificate warnings must NOT be bypassed using verify=False.
        return [], "보안오류", "HTTPS 인증서 확인 실패 · 보안 경고 우회 금지 · 대체 채용 링크 확인", False
    except (requests.RequestException, ValueError, json.JSONDecodeError) as e:
        return [], "실패", (type(e).__name__+": "+str(e))[:170], False


def scrape_browser_fallback(renderer, company: dict) -> tuple[list[dict], str]:
    """Inspect rendered public board without assuming a full listing."""
    adapter = company.get("adapter")
    url = company.get("url", "")
    selectors = {
        "daesung": "a[href*='/Recruit/Posting-view/']",
        "angel": "a[href*='/recruit/notice/']",
        "hl_imweb": "a[href*='idx=']",
        "careers_team": "a[href*='/job-descriptions/']",
    }
    html, actual, error = renderer.fetch_html(url, wait_for=selectors.get(adapter, ""))
    if error or not html:
        return [], error or "브라우저 응답 본문 없음"
    if adapter == "daesung":
        posts = parse_daesung_robotics_listing(company, html, actual)
    elif adapter in ("hl_imweb", "beyond_imweb"):
        posts, _ = parse_public_imweb_board(company, html, actual)
    elif adapter == "careers_team":
        posts, _ = parse_careers_team_listing(company, html, actual)
    elif adapter in FIND_PATTERNS:
        posts, _ = parse_listing(company, html, actual)
        if adapter == "angel":
            soup = BeautifulSoup(html, "html.parser")
            total = re.search(r"총\s*(\d{1,3})\s*건의\s*공고가\s*진행중", soup.get_text(" ",strip=True))
            expected = int(total.group(1)) if total else 0
            if expected > len(posts):
                page_urls = []
                for a in soup.select("a[href]"):
                    target = urllib.parse.urljoin(actual, a.get("href", ""))
                    p = urllib.parse.urlsplit(target)
                    if (p.hostname == urllib.parse.urlsplit(actual).hostname and
                            p.path.rstrip("/") == "/ko/recruit/notice" and
                            re.search(r"(?:^|&)page=[2-4](?:&|$)", p.query)):
                        page_urls.append(target)
                if not page_urls:
                    page_urls = [urllib.parse.urljoin(actual, "/ko/recruit/notice?page=2")]
                for target in sorted(set(page_urls))[:3]:
                    if len(posts) >= expected: break
                    next_html, base, note = renderer.fetch_html(
                        target, wait_for=selectors["angel"])
                    if note: continue
                    more, _ = parse_listing(company, next_html, base)
                    posts = list({j["id"]: j for j in posts + more}.values())
    else:
        posts = collect_jsonld(BeautifulSoup(html, "html.parser"), company, actual)
    for job in posts:
        # The original parser may know explicit open evidence (e.g. Daesung D-N).
        # Generic browser observations alone never authorize a definite open status.
        if job.get("verification") == "official" and adapter in (
                "angel", "hl_imweb", "careers_team"):
            job["verification"] = "official_unverified"
            job["status"] = "확인필요"
        job["source"] = "공식 채용페이지"
    return posts[:MAX_JOBS_PER_SOURCE], (
        f"브라우저 공식 게시글 {len(posts)}건 판독 · 접수 여부/전체 페이지 확인 필요"
        if posts else "브라우저 렌더링 후에도 공고 미판독(없음 확정 불가)")


def rss_candidates(session: requests.Session, company: dict) -> tuple[list[dict], str]:
    # Search results are leads, never proof that a job is still open.
    query = '"' + company["name"] + '" 채용 채용공고 2026'
    url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote(query)
    try:
        r = fetch(session, url)
        root = ET.fromstring(r.content)
        seen = set()
        jobs = []
        for el in root.findall("./channel/item"):
            title = tidy(el.findtext("title") or "")
            link = tidy(el.findtext("link") or "")
            desc = tidy(BeautifulSoup(el.findtext("description") or "", "html.parser").get_text(" "))
            if not safe_link(link) or not host_allowed(link, RSS_HOSTS): continue
            if company["name"].replace(" ", "").lower() not in (title+" "+desc).replace(" ", "").lower(): continue
            if not HIRE_HINT.search(title) or NOT_JOB.search(title): continue
            if normalized_url(link) in seen: continue
            seen.add(normalized_url(link))
            j = base_job(company, title, link, detail=desc, reliability="search_unverified")
            j["status"] = "확인필요"
            jobs.append(j)
        return jobs[:12], "검색 완료" if jobs else "검색 결과 없음/확인 불가"
    except (requests.RequestException, ET.ParseError, ValueError) as e:
        return [], "검색 실패: " + str(e)[:95]


# Employer aliases only for indexed-link searches. No direct LinkedIn scraping.
LINKEDIN_NAMES = {
    "한화로보틱스": "Hanwha Robotics", "두산로보틱스": "Doosan Robotics",
    "HD현대로보틱스": "HD Hyundai Robotics", "레인보우로보틱스": "Rainbow Robotics",
    "로보티즈": "ROBOTIS", "뉴로메카": "Neuromeka",
    "베어로보틱스": "Bear Robotics", "엔젤로보틱스": "Angel Robotics",
    "고영테크놀러지": "Koh Young Technology", "유진로봇": "Yujin Robot",
    "유일로보틱스": "Yuil Robotics", "로보스타": "Robostar",
    "클로봇": "Clobot", "트위니": "Twinny", "티로보틱스": "T-Robotics",
    "에브리봇": "Everybot", "로보로보": "RoboRobo",
    "에스비비테크": "SBB Tech", "에스피지": "SPG",
    "하이젠알앤엠": "Higen RNM", "브이디컴퍼니": "VD Company",
    "뉴빌리티": "Neubility", "로보케어": "Robocare",
    "큐렉소": "Curexo", "라온테크": "Raontech",
    "휴림로봇": "Hyulim Robot",
    "로보쓰리에이아이앤로보틱스": "Robo3 AI & Robotics",
    "현대무벡스": "Hyundai Movex",
    "에스에프에이": "SFA",
    "제우스": "ZEUS",
    "에이딘로보틱스": "AIDIN Robotics",
    "엔닷라이트": "NdotLight",
    "로보콘": "ROBOCON",
    "비욘드허니컴": "Beyond Honeycomb",
    "로보아르테": "RoboArete",
    "씨메스": "CMES",
    "엘에스티라유텍": "LS THIRA-UTECH",
    "티엑스알로보틱스": "TXR Robotics",
    "빅웨이브로보틱스": "Bigwave Robotics",
    "브릴스": "BRILS",
    "제닉스로보틱스": "Zenix Robotics",
    "피앤에스로보틱스": "P&S Robotics",
    "에스피시스템스": "SP Systems",
    "브이원텍": "V-One Tech",
    "삼익THK": "Samick THK",
    "코윈테크": "Cowintech",
    "삼현": "Samhyeon",
    "케이엔알시스템": "KNR Systems",
    "에이치엘로보틱스": "HL Robotics",
}



# Search-index references must point to an INDIVIDUAL job, not a portal homepage.
# Not a direct crawl: indexed results can be out-of-date and remain unverified.
INDEXED_JOB_PATHS = {
    "리멤버": re.compile(r"^/job/posting/\d+/?$", re.I),
    "원티드": re.compile(r"^/wd/\d+/?$", re.I),
    "잡플래닛": re.compile(r"^/job/(?:postings|posting)/\d+/?$", re.I),
}

def indexed_job_url_valid(platform: str, url: str) -> bool:
    if not safe_link(url) or not host_allowed(url, (BOARD_SITES[platform],)):
        return False
    check = INDEXED_JOB_PATHS.get(platform)
    if check is not None:return bool(check.fullmatch(urllib.parse.urlsplit(url).path))
    if platform in ("잡코리아","사람인","인크루트","LinkedIn"):return True
    # New provider: require an individual-post-shaped URL, not its index/home.
    path=urllib.parse.urlsplit(url).path
    return bool(re.search(r"/(?:job|jobs|posting|postings|position|recruit|vacancy|career)(?:/|[-_])[^/]{5,}",path,re.I))


def company_url_kind(company: dict) -> str:
    """Conservative URL category, not a claim that live vacancies can be parsed."""
    value = company.get("url") or ""
    if not value:
        return "공식 채용 URL 미등록"
    p = urllib.parse.urlsplit(value)
    host = (p.hostname or "").lower()
    address = host + p.path.lower()
    if any(host == d or host.endswith("." + d) for d in (
        "jobkorea.co.kr", "saramin.co.kr", "incruit.com", "jobplanet.co.kr"
    )):
        return "외부 기업별 채용목록"
    if re.search(r"career|recruit|/jobs(?:/|$)|job_posting|채용|/apply(?:/|$)", address):
        return "채용 전용 경로"
    return "기업 홈페이지(채용 전용 아님)"


def board_search_url(platform: str, company_name: str, role_search: bool = False) -> str:
    """Indexed company or service-role jobs; no portal scraping or login bypass."""
    domain = BOARD_SITES[platform]
    if platform == "LinkedIn" and domain == "linkedin.com":
        company_term = LINKEDIN_NAMES.get(company_name, company_name)
        query = 'site:linkedin.com/jobs/view/ "' + company_term + '"'
    elif platform in INDEXED_JOB_PATHS and domain == {
        "리멤버":"career.rememberapp.co.kr", "원티드":"wanted.co.kr",
        "잡플래닛":"jobplanet.co.kr",
    }.get(platform):
        scope = {"리멤버":"site:career.rememberapp.co.kr/job/posting/",
                 "원티드":"site:wanted.co.kr/wd/",
                 "잡플래닛":"site:jobplanet.co.kr/job/"}[platform]
        query = scope + ' "' + company_name + '"'
    else:
        query = 'site:' + domain + ' "' + company_name + '" 채용'
    if role_search:
        # Preserve all specified job terms as an OR group, not as mutually required words.
        group = " OR ".join('"' + word + '"' for word in SERVICE_SEARCH_TERMS)
        query += " (" + group + ")"
    return "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote(query)


def portal_links(company_name: str) -> dict[str,str]:
    # Deep-link into each site's public search screen; never assume results are currently open.
    q=urllib.parse.quote(company_name)
    links = {
        "잡코리아": "https://www.jobkorea.co.kr/Search/?stext=" + q,
        "사람인": "https://www.saramin.co.kr/zf_user/search/recruit?searchword=" + q,
        "인크루트": "https://search.incruit.com/list/search.asp?col=job&kw=" + q,
        "LinkedIn": "https://www.linkedin.com/jobs/search/?keywords=" + urllib.parse.quote(LINKEDIN_NAMES.get(company_name,company_name)) + "&location=South%20Korea",
        # Site-restricted Google searches are intentional: undocumented portal URL
        # parameters can silently show unrelated listings.
        **{
            site: "https://www.google.com/search?q=" + urllib.parse.quote(
                "site:" + domain + " " + '"' + company_name + '" 채용'
            )
            for site, domain in (
                ("리멤버", "career.rememberapp.co.kr/job/posting/"),
                ("원티드", "wanted.co.kr/wd/"),
                ("잡플래닛", "jobplanet.co.kr/job/"),
            )
        },
    }
    original = {"잡코리아":"jobkorea.co.kr","사람인":"saramin.co.kr","인크루트":"search.incruit.com","LinkedIn":"linkedin.com","리멤버":"career.rememberapp.co.kr","원티드":"wanted.co.kr","잡플래닛":"jobplanet.co.kr"}
    for name,domain in BOARD_SITES.items():
        if name not in links or domain != original.get(name):
            links[name]="https://www.google.com/search?q="+urllib.parse.quote('site:'+domain+' "'+company_name+'" 채용')
    return {name:links[name] for name in BOARD_SITES}


def company_identity(text: str) -> str:
    """Normalize common legal entity wrappers but DO NOT equate affiliates."""
    value=tidy(text).lower().replace('㈜','').replace('(주)','').replace('주식회사','')
    return re.sub(r'[^가-힣a-z0-9]+','',value)


def is_indexed_linkedin_job(company: dict, title: str, link: str, description: str = "") -> bool:
    """Indexed individual job links only. No LinkedIn HTML or API requests."""
    if not safe_link(link) or not host_allowed(link, ("linkedin.com",)):
        return False
    path = urllib.parse.urlsplit(link).path
    if not re.fullmatch(r"/jobs/view/[^/?#]+/?", path) or not re.search(r"\d{8,}",path):
        return False
    names = [company["name"], LINKEDIN_NAMES.get(company["name"], "")]
    title_id = company_identity(title)
    in_title = any(company_identity(n) in title_id for n in names if n)
    slug = urllib.parse.unquote(path.lower()).rstrip("/").rsplit("/",1)[-1]
    match = re.search(r"-at-(.+?)-\d{8,}$", slug)
    in_slug = bool(match and any(company_identity(n) == company_identity(match.group(1).replace("-", " ")) for n in names if n))
    return (in_title or in_slug) and bool(HIRE_HINT.search(title + " " + description))


def rss_board_candidates(company: dict, platform: str, session: requests.Session, role_search: bool = False) -> tuple[list[dict],str]:
    # Index is not proof of an active ad. Search both company name and service roles.
    # Never scrape restricted portal HTML or elevate search candidates to "진행".
    try:
        url=board_search_url(platform,company['name'],role_search=role_search)
        r=session.get(url,timeout=(3,8),allow_redirects=True)
        r.raise_for_status()
        if not safe_link(r.url): raise ValueError('RSS redirect URL invalid')
        tree=ET.fromstring(r.content)
        out=[]; seen=set()
        for el in tree.findall('./channel/item'):
            title=tidy(el.findtext('title') or '')
            link=tidy(el.findtext('link') or '')
            desc=tidy(BeautifulSoup(el.findtext('description') or '', 'html.parser').get_text(' '))
            if not indexed_job_url_valid(platform, link):
                continue
            if platform == "LinkedIn":
                # Public search index only; never claim an indexed job is currently open.
                if not is_indexed_linkedin_job(company, title, link, desc): continue
            else:
                normalized_title=company_identity(title)
                if company_identity(company['name']) not in normalized_title: continue
            # "Maintenance" alone is also a maintenance job even without "Engineer".
            has_role = SERVICE_ROLE_RX.search(title + " " + desc)
            if (not (HIRE_HINT.search(title) or (role_search and SERVICE_ROLE_RX.search(title)))
                    or NOT_JOB.search(title)
                    or len(company_identity(title)) <= len(company_identity(company['name']))):
                continue
            if role_search and not has_role:
                continue
            canonical=normalized_url(link)
            if canonical in seen: continue
            seen.add(canonical)
            j=base_job(company,title,link,detail=desc,reliability='search_unverified')
            j['source']=platform+(' 유지보수 검색후보' if role_search else ' 검색후보')
            j['status']='확인필요'
            out.append(j)
        return out[:12],('검색 후보 '+str(len(out))+'건' if out else '색인 결과 없음/검증 불가')
    except (requests.RequestException,ValueError,ET.ParseError) as e:
        return [],'검색 확인 불가: '+type(e).__name__


def saramin_api_candidates(session: requests.Session, company: dict, access_key: str) -> tuple[list[dict],str]:
    """Official Saramin search API requires approved key. Strict company matching."""
    if not access_key: return [],'API 키 미설정(검색 링크 이용)'
    try:
        r=fetch(session,'https://oapi.saramin.co.kr/job-search?'+urllib.parse.urlencode({
            'access-key':access_key,'keywords':company['name'],'count':75,'sort':'pd'}))
        data=r.json()
        if 'result' in data:
            return [],'API 오류: '+tidy(data['result'].get('message',''))[:90]
        records=(data.get('jobs') or {}).get('job') or []
        if isinstance(records,dict):records=[records]
        out=[]
        for item in records:
            employer=((item.get('company') or {}).get('detail') or {}).get('name','')
            if company_identity(employer)!=company_identity(company['name']):continue
            if str(item.get('active',0))!='1':continue
            position=item.get('position') or {}
            title=tidy(position.get('title',''))
            url=item.get('url','')
            if not title or not safe_link(url) or not host_allowed(url,('saramin.co.kr',)):continue
            area=(position.get('location') or {}).get('name','')
            deadline=None
            end=item.get('expiration-timestamp')
            if end and str(end).isdigit():
                deadline=datetime.fromtimestamp(int(end),KST).date().isoformat()
            job=base_job(company,title,url,location=area,deadline=deadline,reliability='platform_api')
            job['source']='사람인 API (진행 확인)'
            out.append(job)
        return out,'API '+str(len(out))+'건 검증(해당기업 일치)'
    except (requests.RequestException,ValueError,TypeError,OverflowError,KeyError) as e:
        return [],'API 확인 실패: '+type(e).__name__


def duplicate_signature(job: dict) -> tuple:
    """Avoid false merges: equal titles and regions are not enough to prove same posting."""
    return (job['company_id'], normalized_url(job['url']))


def deduplicate_sources(discovered: list[dict]) -> list[dict]:
    # Keep one job per stable ID, preserve alternate source URLs and prefer verified official.
    priorities={'official':0,'platform_api':1,'search_unverified':2,'official_unverified':3}
    ordered=sorted(discovered,key=lambda j:priorities.get(j.get('verification'),9))
    out={}; signatures={}
    for j in ordered:
        ident=duplicate_signature(j)
        if ident in signatures:
            prev=out[signatures[ident]]
            if prev['url']!=j['url'] and not any(x.get('url')==j['url'] for x in prev['other_sources']):
                prev['other_sources'].append({'source':j.get('source','대체 출처'),'url':j['url']})
            continue
        if j['id'] in out: continue
        signatures[ident]=j['id']
        out[j['id']]=j
    return list(out.values())


def load_previous() -> dict:
    if not DATA_FILE.exists(): return {}
    try:
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (ValueError,OSError):
        return {}


def repost_title(title: str, company: str = "") -> str:
    """Normalize job title conservatively; do not remove meaningful role terms."""
    value = tidy(title).lower()
    prefix = re.match(r"^\[([^]]{1,60})\]\s*", value)
    if prefix and re.sub(r"[^가-힣a-z0-9]+", "", prefix.group(1)) == re.sub(r"[^가-힣a-z0-9]+", "", company.lower()):
        value = value[prefix.end():]
    value = re.sub(r"^(?:채용|모집)\s*[:：-]\s*", "", value)
    value = re.sub(r"\s*(?:채용|모집)(?:\s*(?:공고|중|의\s*건))?$", "", value)
    return re.sub(r"[^가-힣a-z0-9]+", "", value)


def different_known_regions(left: dict, right: dict) -> bool:
    a, b = (left.get("region") or "미상"), (right.get("region") or "미상")
    return a != "미상" and b != "미상" and a != b


def archive_reposts(jobs: list[dict]) -> None:
    """Keep newest observed posting; preserve older copies as recoverable history."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for j in jobs:
        if j.get("status") in ("마감", "관리제외", "만료추정"):
            continue
        key = (j.get("company_id", ""), repost_title(j.get("title", ""), j.get("company", "")))
        if not key[0] or not key[1]:
            continue
        grouped.setdefault(key, []).append(j)
    for candidates in grouped.values():
        candidates.sort(key=lambda x: (x.get("last_seen") or "", x.get("first_seen") or "", x.get("id") or ""), reverse=True)
        keepers: list[dict] = []
        for j in candidates:
            if any(not different_known_regions(j, k) for k in keepers):
                j["status"] = "만료추정(재게시)"
                j["new"] = False
                j["repost_archived"] = True
                j["repost_archived_reason"] = "같은 기업·제목의 최신 관측 공고를 우선 표시"
            else:
                keepers.append(j)
                j.pop("repost_archived", None)
                j.pop("repost_archived_reason", None)


def can_count_missing(job: dict, source: dict) -> bool:
    """Only a complete, successfully parsed listing of this exact source counts."""
    if job.get("verification") == "official":
        return source.get("complete") is True
    if job.get("source") == "사람인 기업별 공개 채용목록":
        return source.get("saramin_company_complete") is True
    return False


def reconcile(old_data: dict, discovered: list[dict], statuses: dict[str, dict], at: str) -> list[dict]:
    old = {j["id"]: j for j in old_data.get("jobs", []) if isinstance(j, dict) and "id" in j}
    # Consolidate old records only when they point to the same canonical posting URL.
    canonical_ids = {}
    for old_id, previous in list(old.items()):
        link = previous.get("url")
        if not link or not safe_link(link):
            continue
        key = (previous.get("company_id"), normalized_url(link))
        keeper_id = canonical_ids.get(key)
        if keeper_id is None:
            canonical_ids[key] = old_id
            continue
        keeper = old[keeper_id]
        if previous.get("first_seen") and (not keeper.get("first_seen") or previous["first_seen"] < keeper["first_seen"]):
            keeper["first_seen"] = previous["first_seen"]
        others = keeper.setdefault("other_sources", [])
        if link != keeper.get("url") and not any(x.get("url") == link for x in others):
            others.append({"source": previous.get("source", "과거 수집"), "url": link})
        for source in previous.get("other_sources") or []:
            if source.get("url") != keeper.get("url") and not any(x.get("url") == source.get("url") for x in others):
                others.append(source)
        del old[old_id]
    # Preserve historical IDs when URL query tracking parameters are normalized.
    old_links = {(j.get("company_id"), normalized_url(j["url"])): j["id"]
                 for j in old.values() if j.get("url") and safe_link(j["url"])}
    fresh_ids = set()
    baseline = not bool(old_data.get("last_run"))
    today = datetime.fromisoformat(at).date()
    for job in discovered:
        job_id = old_links.get((job.get("company_id"), normalized_url(job["url"])), job["id"])
        job["id"] = job_id
        if job_id in fresh_ids: continue
        fresh_ids.add(job_id)
        prev = old.get(job_id)
        # Preserve confirmed deadline across subsequent company-list rescans.
        if prev and prev.get("deadline") and not job.get("deadline"):
            job["deadline"] = prev["deadline"]
        if prev and prev.get("status_evidence") and not job.get("status_evidence"):
            job["status_evidence"] = prev["status_evidence"]
        job["first_seen"] = (prev or {}).get("first_seen") or at
        job["last_seen"] = at
        job["missing_streak"] = 0
        job["missing_streak_version"] = "v17"
        if job["verification"] not in VERIFIED_SOURCES:
            # A search index sighting never proves an official listing is still open.
            job["status"] = "확인필요"
        else:
            job["status"] = "진행"
        if job.get("deadline"):
            try:
                if datetime.fromisoformat(job["deadline"]).date() < today:
                    job["status"] = "마감"
            except ValueError:
                job["deadline"] = None
        elif prev and prev.get("status") == "마감":
            # A list card without an end date cannot reopen a confirmed closed post.
            job["status"] = "마감"
        job["new"] = not baseline and prev is None and job["verification"] in VERIFIED_SOURCES
        old[job_id] = job
    for job_id, job in old.items():
        if job_id in fresh_ids: continue
        src = statuses.get(job.get("company_id", ""), {})
        if job.get("status") in ("마감", "관리제외"): continue
        if job.get("status") == "만료추정(재게시)":
            job["new"] = False
            continue
        if job.get("deadline"):
            try:
                if datetime.fromisoformat(job["deadline"]).date() < today:
                    job["status"] = "마감"
                    job["new"] = False
                    continue
            except ValueError:
                pass
        # No retroactive increments: count only this run's complete source scan.
        if can_count_missing(job, src):
            prior = int(job.get("missing_streak") or 0) if job.get("missing_streak_version") == "v17" else 0
            job["missing_streak"] = prior + 1
            job["missing_streak_version"] = "v17"
            if job["missing_streak"] >= 10:
                job["status"] = "만료추정"  # Archived, never removed or claimed closed.
        # RSS/search-index misses cannot increase a streak.
        job["new"] = False
    for j in old.values():
        # Backfill worksite classification for v01 history without dropping old jobs.
        j["work_scope"] = classify_work_scope(j.get("location", ""), j.get("region", "미상"))
        j["role_tags"] = classify_roles(j.get("title", ""))
        j["role"] = j["role_tags"][0]
    result = list(old.values())
    archive_reposts(result)
    return sorted(result, key=lambda j:(j["status"]!="진행",not j.get("new", False),j.get("first_seen") or ""), reverse=False)


def run(*, with_search: bool = True, session: requests.Session | None = None) -> dict:
    config = json.loads(ROSTER_FILE.read_text(encoding="utf-8"))
    retired_ids={co["id"] for co in config if co.get("monitor_status")=="deleted"}
    roster=[co for co in config if co.get("monitor_status")!="deleted"]
    prev = load_previous()
    now = iso_now()
    session = session or requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/json,application/rss+xml;q=0.7,*/*;q=0.5", "Accept-Language":"ko-KR,ko;q=0.9,en;q=0.7"})
    discovered = []
    statuses = {}
    try:
        company_board_pages=json.loads(COMPANY_BOARD_FILE.read_text(encoding='utf-8'))
    except (OSError,ValueError):
        company_board_pages={}
    saramin_key=os.environ.get('SARAMIN_ACCESS_KEY','').strip()
    # Search indexes provide candidates only. No passwords, cookie replay, or blocked-site bypass.
    def fetch_boards(company):
        local=requests.Session()
        local.headers.update(session.headers)
        found=[]; notes={}; saramin_pages=[]
        for board in BOARD_SITES:
            from crawler.portal_company import portal_company_page_candidates, valid_site
            observations=[]
            pages=list((company_board_pages.get(company['id']) or {}).get(board,[])[:2])
            # Automatically use a verified company-specific backup listing where possible.
            alternate=(company.get("alternative_careers_url") or "").strip()
            if alternate and valid_site(alternate,board) and alternate not in pages:
                pages.append(alternate)
            for page in pages[:3]:
                posts,info=portal_company_page_candidates(local,company,board,page)
                observations.append(info)
                # A small count is not by itself evidence of complete pagination.
                # Require explicit full-list evidence supplied by the board parser.
                if board == "사람인":
                    # All configured pages must have complete-list evidence.
                    saramin_pages.append(0 < len(posts) < 5 and info.endswith(" · 목록전체확인"))
                for item in posts:
                    job=base_job(company,item['title'],item['url'],
                                 location=item['location'],detail=item['context'],
                                 reliability='search_unverified')
                    job['source']=board+' 기업별 공개 채용목록'
                    job['status']='확인필요'
                    found.append(job)
            matches,note=rss_board_candidates(company,board,local)
            service_matches,service_note=rss_board_candidates(company,board,local,role_search=True)
            found.extend(matches)
            found.extend(service_matches)
            notes[board]=(' / '.join(observations)+'; ' if observations else '')+(
                '기업명 검색: '+note+' / 유지보수 검색: '+service_note)
        if saramin_key:
            verified,note=saramin_api_candidates(local,company,saramin_key)
            found.extend(verified)
            notes['사람인 API']=note
        else:
            notes['사람인 API']='API 키 미설정(검색후보만 표시)'
        local.close()
        return company['id'],found,notes,bool(saramin_pages) and all(saramin_pages)

    from crawler.browser_fallback import BrowserRenderer, allow_browser, MAX_BROWSER_PAGES
    browser_count = 0
    with BrowserRenderer() as renderer:
      for company in roster:
        if company.get("monitor_status")=="pass":
            official,status,detail,complete=[], "패스", "공식 URL 점검 사용자 패스 · 전문사이트 검색은 계속", False
        else:
            official,status,detail,complete=scrape_official(session,company)
        collection_method = "정적 HTML/API"
        if browser_count < MAX_BROWSER_PAGES and allow_browser(company, status, len(official)):
            browser_count += 1
            try:
                browser_posts, browser_note = scrape_browser_fallback(renderer, company)
            except Exception as exc:
                browser_posts, browser_note = [], "브라우저 파서 오류: " + type(exc).__name__
                LOG.exception("Browser parse failed for %s", company["id"])
            collection_method = "브라우저 재검증"
            if browser_posts:
                official = browser_posts
                detail = browser_note
                complete = False
            else:
                detail = detail + " · " + browser_note
        discovered.extend(official)
        statuses[company['id']]={
            'id':company['id'],'name':company['name'],'group':company['group'],
            'sector':company['sector'],'url':company.get('url'),
            'adapter':company['adapter'],'status':status,'detail':detail,
            'collection_method': collection_method,
            'monitor_status':company.get("monitor_status","active"),
            'investors':company.get('investors',''),
            'display_name':company.get('display_name',''),
            'investment_relation_type':company.get('investment_relation_type',''),
            'investment_relation':company.get('investment_relation',''),
            'investment_source_url':company.get('investment_source_url'),
            'size_evidence_url':company.get('size_evidence_url'),
            'listing_status':company.get('listing_status',''),
            'focus':company.get('focus',''),
            'checked_at':now,'official_count':len(official),'candidate_count':0,
            'official_url_kind':company_url_kind(company),
            'official_url_note':company.get('official_url_note',''),
            'search_status':'검색 미실행','complete':complete,
            'portal_links':portal_links(company['name']),'portal_results':{},
            'alternative_careers_url':company.get('alternative_careers_url'),
            'official_access':'보안 경고' if status=='보안오류' else ('접속 성공' if status in ('성공','제한') else '확인 불가'),
        }
        LOG.info('%-14s %-4s official=%d %s',company['id'],status,len(official),detail)
        time.sleep(0.15)
    if with_search:
        # Bounded parallelism prevents 90 sequential RSS requests from making workflow appear frozen.
        with ThreadPoolExecutor(max_workers=6) as executor:
            futures={executor.submit(fetch_boards,c):c['id'] for c in roster}
            for fut in as_completed(futures):
                company_id=futures[fut]
                try:
                    _,found,notes,full_saramin=fut.result()
                except Exception as exc:
                    found,notes,full_saramin=[],{'오류':type(exc).__name__},False
                discovered.extend(found)
                statuses[company_id]['candidate_count']=sum(j['verification']=='search_unverified' for j in found)
                statuses[company_id]['portal_results']=notes
                statuses[company_id]['saramin_company_complete']=full_saramin
                statuses[company_id]['search_status']='전문 채용사이트 7곳: 기업명+유지보수 직무 검색' if notes else '검색 미실행'
    jobs = reconcile(prev, deduplicate_sources(discovered), statuses, now)
    for job in jobs:
        if job.get("company_id") in retired_ids:
            job["status"]="관리제외"
            job["new"]=False
    from crawler.job_status import update_jobkorea_statuses
    detail_check = update_jobkorea_statuses(session, jobs, now=datetime.fromisoformat(now))
    LOG.info("JobKorea status checks: %s", detail_check)
    # Keep archived closed posts for the '마감' tab; the default page hides them.
    jobs.sort(key=lambda j: (j.get("status") in ("마감","만료추정","만료추정(재게시)"), not j.get("new", False), j.get("first_seen") or ""))
    result = {"version": "v20", "last_run": now, "timezone": "Asia/Seoul", "companies": list(statuses.values()), "jobs": jobs,
              "history": ([{"time":now, "jobs_official":sum(1 for j in jobs if j.get("verification")=="official" and j.get("status")=="진행"),
                           "success":sum(s["status"]=="성공" for s in statuses.values()),
                           "limited":sum(s["status"] in ("제한","미설정") for s in statuses.values()),
                           "failed":sum(s["status"]=="실패" for s in statuses.values())}] + prev.get("history", []))[:30]}
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(DATA_FILE)
    LOG.info("Wrote %s: %d jobs / %d companies", DATA_FILE, len(jobs), len(roster))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-search",action="store_true",help="disable RSS discovery when testing")
    parser.add_argument("--verbose",action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    run(with_search=not args.no_search)
