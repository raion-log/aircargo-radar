#!/usr/bin/env python3
"""Collect air-cargo / logistics AI job openings and build the static widget.

Outputs:
  docs/jobs.json   machine-readable snapshot
  docs/index.html  self-contained summary / widget page
"""

from __future__ import annotations

import gzip
import html
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
JOBS_FILE = DOCS_DIR / "jobs.json"
INDEX_FILE = DOCS_DIR / "index.html"

UA = "PersonalJobWatch/1.0"
KST = timezone(timedelta(hours=9))
MAX_BYTES = 5_000_000


def fetch_bytes(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "Accept-Encoding": "identity",
            "User-Agent": UA,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError(f"response too large ({len(raw)} bytes)")
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            raw = gzip.decompress(raw)
    return raw


def fetch_text(url: str, timeout: int = 20) -> str:
    return fetch_bytes(url, timeout=timeout).decode("utf-8", errors="replace")


def strip_html(raw_html: str) -> str:
    text = html.unescape(raw_html or "")
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def snippet(text: str, limit: int = 360) -> str:
    return text[:limit] + ("..." if len(text) > limit else "")


MONTHS = {
    name: idx
    for idx, names in enumerate(
        [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
         ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
         ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
         ("dec", "december")],
        start=1,
    )
    for name in names
}
DEADLINE_HINT = re.compile(
    r"\b(?:application deadline|deadline|closing date|closes? on|apply by|apply before"
    r"|applications? (?:will )?close)\b|마감일?|접수\s*기한|지원\s*기한",
    re.I,
)
DATE_PATTERNS = [
    # 2026-12-31, 2026.12.31, 2026/12/31
    (re.compile(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})"), lambda m: (m[1], m[2], m[3])),
    # 2026년 12월 31일
    (re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"), lambda m: (m[1], m[2], m[3])),
    # December 31, 2026 / Dec 31 2026
    (re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})"),
     lambda m: (m[3], MONTHS.get(m[1].lower()), m[2])),
    # 31 December 2026 / 31st Dec, 2026
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})"),
     lambda m: (m[3], MONTHS.get(m[2].lower()), m[1])),
]


def iso_date(value: object) -> str:
    """'2026-12-31T23:59:00Z' or '2026-12-31' -> '2026-12-31'; anything else -> ''."""
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    if not match:
        return ""
    try:
        return date(int(match[1]), int(match[2]), int(match[3])).isoformat()
    except ValueError:
        return ""


def parse_date(text: str) -> str:
    """The first real calendar date written in the text, as YYYY-MM-DD, or ''."""
    found: list[tuple[int, str]] = []
    for pattern, parts in DATE_PATTERNS:
        for match in pattern.finditer(text):
            year, month, day = parts(match)
            try:
                found.append((match.start(), date(int(year), int(month), int(day)).isoformat()))
                break
            except (TypeError, ValueError):
                continue
    return min(found)[1] if found else ""


def find_deadline(text: str) -> str:
    """A closing date written next to a deadline phrase in a posting's text, or ''."""
    for match in DEADLINE_HINT.finditer(text or ""):
        found = parse_date(text[match.end(): match.end() + 30])
        if found:
            return found
    return ""


def cargoone_status_job(count: int) -> dict:
    return {
        "id": "cargoone_status",
        "company": "cargo.one",
        "source": "cargo.one/careers",
        "source_type": "공식 채용관",
        "title": f"현재 오픈 공고 {count}건 (워치 대기)",
        "location": "Berlin / Remote",
        "comp": "공고 오픈 시 확인",
        "upside": "유럽 1티어 항공화물 AI 마켓플레이스",
        "summary": (
            "에미레이트 스카이카고 등 항공사 파트너십과 AI OS 전환 진행 중. "
            "매일 새 공고 오픈 여부를 감시합니다."
        ),
        "url": "https://www.cargo.one/careers",
        "deadline": "",
        "deadline_note": "오픈 공고 없음 (워치 대기)",
    }


def fetch_cargoone() -> list[dict]:
    """Read cargo.one's Ashby board; fall back to the careers page counter."""
    ashby_error = None
    try:
        raw = fetch_text(
            "https://api.ashbyhq.com/posting-api/job-board/cargo-one?includeCompensation=true"
        )
        data = json.loads(raw)
        ashby_jobs = data.get("jobs")
        if not isinstance(ashby_jobs, list):
            raise ValueError("invalid Ashby response")
        if not ashby_jobs:
            return [cargoone_status_job(0)]

        jobs = []
        for idx, item in enumerate(ashby_jobs):
            jid = str(item.get("id") or f"cargoone_{idx}")
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            body = item.get("descriptionPlain") or strip_html(
                item.get("descriptionHtml", "")
            )
            loc = item.get("location") or (
                "Remote" if item.get("isRemote") else "Berlin / Remote"
            )
            comp = item.get("compensationTierSummary") or "공고 원문 내 보상 정보 확인"
            jobs.append(
                {
                    "id": f"cargoone_{jid}",
                    "company": "cargo.one",
                    "source": "Ashby (공식 ATS)",
                    "source_type": "공식 채용관",
                    "title": title,
                    "location": str(loc).strip(),
                    "comp": str(comp),
                    "upside": "유럽 1티어 항공화물 AI 마켓플레이스 · 풀리모트",
                    "summary": snippet(body)
                    or "cargo.one 공식 공고 상세 페이지에서 자격 요건을 확인하세요.",
                    "url": item.get("jobUrl") or "https://jobs.ashbyhq.com/cargo-one",
                    "deadline": iso_date(item.get("applicationDeadline")) or find_deadline(body),
                    "posted": iso_date(item.get("publishedAt")),
                }
            )
        return jobs or [cargoone_status_job(0)]
    except Exception as exc:  # noqa: BLE001 - keep the daily snapshot alive
        ashby_error = exc

    # Fallback used by the original Flask app.
    try:
        co_html = fetch_text("https://www.cargo.one/careers")
        match = re.search(r"Open Positions\s*\((\d+)\)", co_html)
        if not match:
            raise ValueError("open positions counter not found")
        return [cargoone_status_job(int(match.group(1)))]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Ashby failed ({ashby_error}); careers page failed ({exc})"
        ) from exc


def scrape_all() -> dict:
    jobs: list[dict] = []
    errors: list[str] = []

    # 1. Singapore Airlines AI / IT search
    try:
        sq_html = fetch_text("https://careers.singaporeair.com/sia/search/?q=AI")
        sq_links = list(
            dict.fromkeys(re.findall(r'href="(/sia/job/[^"]+)"', sq_html))
        )
        if not sq_links:
            raise ValueError("no job links found")
        for path in sq_links:
            parts = [p for p in path.split("/") if p]
            jid = parts[-1] if parts else path
            slug = parts[2] if len(parts) >= 3 else path
            title = urllib.parse.unquote(slug).replace("-", " ")
            jobs.append(
                {
                    "id": f"sq_{jid}",
                    "company": "Singapore Airlines (AI/IT)",
                    "source": "careers.singaporeair.com",
                    "source_type": "공식 채용관",
                    "title": title,
                    "location": "Singapore (본사)",
                    "comp": "싱가포르 테크 시세 S$100k~180k+ (약 1~1.9억)",
                    "upside": "일반 항공 영업 아닌 본사 AI/IT 보상 테이블 · 상시 채용",
                    "summary": (
                        "싱가포르항공 본사 IT / AI Center of Excellence 공고. "
                        "LLM Gateway, Agent Orchestration, Eval, AIOps 등 테크 직군 중심. "
                        "개발 경력 3~5년+ 및 현지 이주 조건."
                    ),
                    "url": "https://careers.singaporeair.com" + path,
                    "deadline": "",
                    "deadline_note": "상시 채용 (공고에 마감일 없음)",
                }
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"SQ: {exc}")

    # 2. project44 (Greenhouse API with content)
    try:
        p44_data = json.loads(
            fetch_text(
                "https://boards-api.greenhouse.io/v1/boards/project44/jobs?content=true"
            )
        )
        p44_jobs = p44_data.get("jobs")
        if not isinstance(p44_jobs, list):
            raise ValueError("invalid Greenhouse response")
        for item in p44_jobs:
            jid = str(item.get("id", ""))
            title = str(item.get("title", ""))
            loc = ((item.get("location") or {}).get("name") or "미표기").strip()
            url = item.get(
                "absolute_url", "https://job-boards.greenhouse.io/project44"
            )
            body = strip_html(item.get("content", ""))
            deadline = iso_date(item.get("application_deadline"))
            if "application_deadline" not in item and jid:
                # the board list may leave the field out; the single posting carries it
                try:
                    detail = json.loads(
                        fetch_text(
                            f"https://boards-api.greenhouse.io/v1/boards/project44/jobs/{jid}"
                        )
                    )
                    deadline = iso_date(detail.get("application_deadline"))
                except Exception:  # noqa: BLE001 - the deadline is optional
                    pass
            is_sdr = "sales development" in title.lower() or "sdr" in title.lower()
            jobs.append(
                {
                    "id": f"p44_{jid}",
                    "company": "project44",
                    "source": "Greenhouse (공식 ATS)",
                    "source_type": "공식 채용관",
                    "title": title,
                    "location": loc,
                    "comp": "글로벌 물류 SaaS 시세 (공고 원문 내 지역별 확인)",
                    "upside": (
                        "참고용 (SDR 다운그레이드 주의)"
                        if is_sdr
                        else "글로벌 티어 · 항공사/선사 API 연동 PM·세일즈"
                    ),
                    "summary": snippet(body)
                    or "Greenhouse 공식 공고 상세 페이지에서 자격 요건과 보상을 확인하세요.",
                    "url": url,
                    "deadline": deadline or find_deadline(body),
                    "posted": iso_date(item.get("first_published") or item.get("updated_at")),
                }
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"project44: {exc}")

    # 3. CargoAi career page headings
    try:
        ca_html = fetch_text("https://www.cargoai.co/career/")
        h3s = [
            strip_html(x)
            for x in re.findall(r"<h3[^>]*>(.*?)</h3>", ca_html, re.S)
        ]
        h3s = [h for h in h3s if h]
        if not h3s:
            raise ValueError("no role headings found")
        for idx, role in enumerate(h3s):
            jobs.append(
                {
                    "id": f"cargoai_{idx}",
                    "company": "CargoAi",
                    "source": "cargoai.co/career",
                    "source_type": "공식 채용관",
                    "title": f"{role} (상시 오픈)",
                    "location": "22개국 풀리모트 (싱가포르 본사)",
                    "comp": "리모트 7,000만~1억 초반 예상 (현지 S$91k~180k)",
                    "upside": "한국 오피스 공백 · MCP Connector·VP of AI 본진",
                    "summary": (
                        f"CargoAi {role} 직군 상시 리모트 채용. "
                        "KE·OZ·KJ 연동 완료 상태라 한국·동북아 시장 담당 명분 적합."
                    ),
                    "url": "https://www.cargoai.co/career/",
                    "deadline": "",
                    "deadline_note": "상시 채용",
                }
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"CargoAi: {exc}")

    # 4. cargo.one (Ashby board, with careers-page fallback)
    try:
        jobs.extend(fetch_cargoone())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"cargo.one: {exc}")

    # 5. Curated job boards (stable watch links)
    jobs.append(
        {
            "id": "portlogics_fde",
            "company": "포트로직스 (국내 FDE)",
            "source": "Aply (구인구직 플랫폼)",
            "source_type": "구인구직 사이트",
            "title": "[FDE] Forward Deployed Engineer - 오퍼레이션 셀",
            "location": "경기도 성남시",
            "comp": "국내 물류 AI 스타트업 정규직",
            "upside": "물류 도메인 먼저 + Claude Code/Codex 실무 · 단 개발 5년+ 갭",
            "summary": (
                "운영 담당자 옆에서 일 정의부터 배포까지 맡는 물류 FDE 포지션. "
                "세관/선사/메일/PDF 통합 및 AI 문서 추출. 개발 경력 5년 이상 요건 참고."
            ),
            "url": "https://aply.global/talent/jobs/dcd10dd8-1b6a-465c-bc56-ee5865862d5e",
            "deadline": "",
            "deadline_note": "마감일은 공고 원문에서 확인",
        }
    )
    jobs.append(
        {
            "id": "builtin_freightos",
            "company": "Freightos (WebCargo)",
            "source": "Built In (글로벌 테크 채용)",
            "source_type": "구인구직 사이트",
            "title": "APAC Business Development / Account Executive (Remote)",
            "location": "APAC 풀리모트",
            "comp": "글로벌 상장사 리모트 시세 (별도 협의)",
            "upside": "한국어·항공화물 운임 플랫폼 우대 · 단 SDR 콜드콜 성향은 제외",
            "summary": (
                "Built In에 올라오는 Freightos/WebCargo APAC 리모트 세일즈·BD 라인. "
                "콜드콜 SDR이 아닌 에어로링크 과장급 이상 Account Executive·PM 포지션 위주로 선별."
            ),
            "url": "https://builtin.com/company/freightos/jobs",
            "deadline": "",
            "deadline_note": "공고 모음 링크 (개별 마감일 없음)",
        }
    )
    jobs.append(
        {
            "id": "linkedin_aircargo_ai",
            "company": "글로벌 항공화물 AI 전반",
            "source": "LinkedIn Jobs",
            "source_type": "구인구직 사이트",
            "title": "CargoAi · Flexport · Freightos · SQ AI 맞춤 검색",
            "location": "Singapore / APAC / Remote",
            "comp": "포지션별 상이",
            "upside": "채용 담당자 직통 DM · 공고 알림 연동 필수",
            "summary": (
                "LinkedIn Jobs에서 Air Cargo AI / Forward Deployed / Technical PM 키워드와 "
                "타깃사 알림을 켜두고, 공고 올라온 직후 리크루터·팀장에게 바로 접촉하는 용도."
            ),
            "url": (
                "https://www.linkedin.com/jobs/search/?keywords=CargoAi%20OR%20Freightos%20"
                "OR%20%22Forward%20Deployed%22%20logistics"
            ),
            "deadline": "",
            "deadline_note": "검색 링크 (개별 마감일 없음)",
        }
    )

    for job in jobs:
        # every posting says when it closes: a date, or why there is none
        job.setdefault("deadline", "")
        job.setdefault("posted", "")
        if not job.get("deadline_note"):
            job["deadline_note"] = "" if job["deadline"] else "공고에 마감일 없음"

    official_count = sum(1 for j in jobs if j["source_type"] == "공식 채용관")
    board_count = sum(1 for j in jobs if j["source_type"] == "구인구직 사이트")
    synced_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    return {
        "synced_at": synced_at,
        "count": len(jobs),
        "official_count": official_count,
        "board_count": board_count,
        "errors": errors,
        "jobs": jobs,
    }


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def format_kst(iso_text: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_text.replace("Z", "+00:00"))
        return dt.astimezone(KST).strftime("%Y.%m.%d %H:%M KST")
    except Exception:  # noqa: BLE001
        return iso_text


def render_index(data: dict) -> str:
    jobs = data.get("jobs", [])
    count = int(data.get("count", len(jobs)))
    official_count = int(data.get("official_count", 0))
    board_count = int(data.get("board_count", 0))
    synced_kst = format_kst(str(data.get("synced_at", "")))
    errors = data.get("errors", []) or []

    company_order: list[str] = []
    company_counts: dict[str, int] = {}
    for job in jobs:
        company = str(job.get("company") or "기타")
        if company not in company_counts:
            company_order.append(company)
            company_counts[company] = 0
        company_counts[company] += 1

    chip_html = [
        f'<button class="chip active" type="button" data-filter="all">전체 <span class="chip-count">{count}</span></button>',
        f'<button class="chip" type="button" data-filter="official">공식 채용관 <span class="chip-count">{official_count}</span></button>',
        f'<button class="chip" type="button" data-filter="board">구인구직 사이트 <span class="chip-count">{board_count}</span></button>',
    ]
    for idx, company in enumerate(company_order):
        chip_html.append(
            f'<button class="chip" type="button" data-filter="company:{idx}">'
            f'{esc(company)} <span class="chip-count">{company_counts[company]}</span></button>'
        )

    job_cards: list[str] = []
    for job in jobs:
        source_type = str(job.get("source_type") or "공식 채용관")
        is_official = source_type == "공식 채용관"
        kind = "official" if is_official else "board"
        badge_class = "badge-official" if is_official else "badge-board"
        company = str(job.get("company") or "기타")
        company_idx = company_order.index(company)
        job_id = esc(job.get("id", ""))
        url = str(job.get("url") or "#")
        if not (url.startswith("https://") or url.startswith("http://")):
            url = "#"
        job_cards.append(
            f'''
      <details class="job" id="job-{job_id}" data-kind="{kind}" data-company-index="{company_idx}">
        <summary class="job-summary">
          <div class="job-main">
            <div class="meta-row">
              <span class="badge {badge_class}">{esc(source_type)}</span>
              <span class="company">{esc(company)}</span>
              <span class="source">{esc(job.get("source", ""))}</span>
            </div>
            <div class="job-title">{esc(job.get("title", ""))}</div>
            <div class="job-location">{esc(job.get("location", ""))}</div>
          </div>
          <span class="chevron" aria-hidden="true"></span>
        </summary>
        <div class="job-detail">
          <dl class="facts">
            <div class="fact"><dt>처우/시세</dt><dd>{esc(job.get("comp", ""))}</dd></div>
            <div class="fact"><dt>업사이드</dt><dd>{esc(job.get("upside", ""))}</dd></div>
            <div class="fact"><dt>마감</dt><dd>{esc(job.get("deadline") or job.get("deadline_note") or "공고에 마감일 없음")}</dd></div>
          </dl>
          <p class="summary-text">{esc(job.get("summary", ""))}</p>
          <div class="actions">
            <a class="btn-link primary" href="{esc(url)}" target="_blank" rel="noopener noreferrer">공고 원문 열기 ↗</a>
          </div>
        </div>
      </details>'''
        )

    errors_html = ""
    if errors:
        error_items = "".join(f"<li>{esc(err)}</li>" for err in errors)
        errors_html = f'''
    <section class="errors" aria-label="수집 오류">
      <strong>일부 소스 응답 오류</strong>
      <ul>{error_items}</ul>
    </section>'''

    list_html = "\n".join(job_cards) if job_cards else '<div class="empty">수집된 공고가 없어.</div>'

    return f'''<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta name="description" content="항공화물·물류 AI 채용 레이더 — 싱가포르항공, project44, CargoAi, cargo.one 공고를 매일 자동 수집" />
  <meta property="og:title" content="항공화물 AI 채용 레이더" />
  <meta property="og:description" content="공식 채용관 {official_count}건 · 구인구직 사이트 {board_count}건 · 매일 10:25 KST 자동 갱신" />
  <title>항공화물 AI 채용 레이더</title>
  <style>
    :root {{
      --ground: #f5f6f8;
      --card: #ffffff;
      --fill: #f3f4f6;
      --text: #111214;
      --quiet: #5f6570;
      --faint: #979da7;
      --key: #111214;
      --on-key: #ffffff;
      --line: rgba(17, 18, 20, 0.08);
      --green: #15803d;
      --green-bg: rgba(21, 128, 61, 0.10);
      --blue: #1d4ed8;
      --blue-bg: rgba(29, 78, 216, 0.10);
      --red: #b91c1c;
      --red-bg: rgba(185, 28, 28, 0.08);
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --ground: #0f1013;
        --card: #1a1c21;
        --fill: rgba(255, 255, 255, 0.055);
        --text: #f4f5f7;
        --quiet: #b6bac4;
        --faint: #7e8490;
        --key: #f4f5f7;
        --on-key: #111214;
        --line: rgba(255, 255, 255, 0.09);
        --green: #4ade80;
        --green-bg: rgba(74, 222, 128, 0.14);
        --blue: #60a5fa;
        --blue-bg: rgba(96, 165, 250, 0.14);
        --red: #fca5a5;
        --red-bg: rgba(252, 165, 165, 0.10);
      }}
    }}
    * {{ box-sizing: border-box; }}
    [hidden] {{ display: none !important; }}
    html {{ -webkit-text-size-adjust: 100%; }}
    body {{
      margin: 0;
      background: var(--ground);
      color: var(--text);
      font-family: Pretendard, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR", system-ui, sans-serif;
      font-variant-numeric: tabular-nums;
      word-break: keep-all;
      overflow-wrap: break-word;
      -webkit-tap-highlight-color: transparent;
      padding: 16px 16px calc(32px + env(safe-area-inset-bottom));
    }}
    a {{ color: inherit; }}
    .wrap {{
      max-width: 820px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .card {{
      background: var(--card);
      border-radius: 22px;
      padding: 18px 20px;
      border: 1px solid var(--line);
      min-width: 0;
    }}
    .eyebrow {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-size: 11px;
      font-weight: 800;
      letter-spacing: 0.12em;
      color: var(--quiet);
      text-transform: uppercase;
      margin-bottom: 10px;
    }}
    .eyebrow::before {{
      content: "";
      width: 7px;
      height: 7px;
      border-radius: 999px;
      background: var(--green);
      box-shadow: 0 0 0 4px var(--green-bg);
    }}
    .hero-top {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
    }}
    .hero-title {{
      font-size: 22px;
      font-weight: 800;
      line-height: 1.22;
      margin: 0;
      letter-spacing: -0.02em;
      text-wrap: balance;
    }}
    .hero-sub {{
      font-size: 13px;
      color: var(--quiet);
      margin: 7px 0 0;
      line-height: 1.5;
    }}
    .sync-pill {{
      flex-shrink: 0;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 11px;
      border-radius: 999px;
      background: var(--fill);
      color: var(--quiet);
      font-size: 11.5px;
      font-weight: 700;
      white-space: nowrap;
    }}
    .sync-pill::before {{
      content: "";
      width: 6px;
      height: 6px;
      border-radius: 999px;
      background: var(--green);
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      margin-top: 16px;
    }}
    .stat {{
      background: var(--fill);
      border-radius: 14px;
      padding: 11px 12px;
      min-width: 0;
    }}
    .stat-value {{
      font-size: 22px;
      font-weight: 800;
      line-height: 1.1;
      letter-spacing: -0.02em;
    }}
    .stat-label {{
      font-size: 11.5px;
      color: var(--quiet);
      margin-top: 4px;
    }}
    .hero-links {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 14px;
    }}
    .btn-link {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      text-decoration: none;
      background: var(--fill);
      color: var(--text);
      font-size: 12.5px;
      font-weight: 700;
      padding: 8px 12px;
      border-radius: 10px;
      min-height: 36px;
      transition: transform 120ms ease-out, opacity 120ms ease-out;
    }}
    .btn-link:active {{ transform: scale(0.97); }}
    .btn-link.primary {{
      background: var(--key);
      color: var(--on-key);
    }}
    .errors {{
      background: var(--red-bg);
      color: var(--red);
      border-radius: 16px;
      padding: 13px 16px;
      font-size: 12.5px;
      line-height: 1.5;
    }}
    .errors ul {{ margin: 6px 0 0; padding-left: 18px; }}
    .filters {{
      display: flex;
      gap: 8px;
      overflow-x: auto;
      scrollbar-width: none;
      padding: 2px 1px;
      min-width: 0;
    }}
    .filters::-webkit-scrollbar {{ display: none; }}
    .chip {{
      appearance: none;
      border: 1px solid var(--line);
      background: var(--card);
      color: var(--quiet);
      font-family: inherit;
      font-size: 12.5px;
      font-weight: 700;
      padding: 8px 12px;
      border-radius: 999px;
      min-height: 38px;
      cursor: pointer;
      white-space: nowrap;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: transform 120ms ease-out, background 120ms ease-out;
    }}
    .chip:active {{ transform: scale(0.97); }}
    .chip.active {{
      background: var(--key);
      color: var(--on-key);
      border-color: var(--key);
    }}
    .chip-count {{
      font-size: 11px;
      opacity: 0.62;
    }}
    .list-head {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 8px;
      padding: 2px 4px 0;
    }}
    .list-title {{
      margin: 0;
      font-size: 15px;
      font-weight: 800;
    }}
    .list-count {{
      font-size: 12px;
      color: var(--quiet);
    }}
    .job-list {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .job {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 16px;
      overflow: hidden;
    }}
    .job-summary {{
      list-style: none;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 14px 15px;
      cursor: pointer;
    }}
    .job-summary::-webkit-details-marker {{ display: none; }}
    .job-main {{ flex: 1; min-width: 0; }}
    .meta-row {{
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
      font-size: 11.5px;
      line-height: 1.4;
    }}
    .badge {{
      font-size: 10.5px;
      font-weight: 800;
      padding: 2px 7px;
      border-radius: 999px;
    }}
    .badge-official {{ background: var(--green-bg); color: var(--green); }}
    .badge-board {{ background: var(--blue-bg); color: var(--blue); }}
    .company {{ font-weight: 800; }}
    .source {{
      color: var(--quiet);
      background: var(--fill);
      padding: 2px 7px;
      border-radius: 999px;
    }}
    .job-title {{
      font-size: 15px;
      font-weight: 800;
      line-height: 1.35;
      margin-top: 6px;
      letter-spacing: -0.01em;
    }}
    .job-location {{
      font-size: 12.5px;
      color: var(--quiet);
      margin-top: 3px;
    }}
    .chevron {{
      width: 9px;
      height: 9px;
      border-right: 2px solid var(--faint);
      border-bottom: 2px solid var(--faint);
      transform: rotate(45deg);
      transition: transform 160ms ease;
      flex-shrink: 0;
      margin-top: -3px;
    }}
    .job[open] .chevron {{ transform: rotate(225deg); margin-top: 3px; }}
    .job-detail {{
      padding: 0 15px 15px;
      display: flex;
      flex-direction: column;
      gap: 11px;
    }}
    .facts {{
      margin: 0;
      display: grid;
      gap: 5px;
      font-size: 12.5px;
      line-height: 1.5;
    }}
    .fact {{
      display: flex;
      gap: 9px;
    }}
    .fact dt {{
      width: 68px;
      flex-shrink: 0;
      color: var(--quiet);
    }}
    .fact dd {{ margin: 0; flex: 1; min-width: 0; }}
    .summary-text {{
      margin: 0;
      background: var(--fill);
      border-radius: 11px;
      padding: 11px 12px;
      font-size: 12.5px;
      line-height: 1.55;
    }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .empty {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 18px;
      color: var(--quiet);
      font-size: 13px;
      text-align: center;
    }}
    .footer {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 8px 14px;
      padding: 4px 6px 0;
      font-size: 11.5px;
      color: var(--quiet);
      line-height: 1.5;
    }}
    .footer-links {{ display: flex; flex-wrap: wrap; gap: 10px; }}
    .footer a {{ text-decoration: underline; text-underline-offset: 2px; }}
    @media (max-width: 520px) {{
      body {{ padding: 12px 12px calc(28px + env(safe-area-inset-bottom)); }}
      .card {{ padding: 16px; border-radius: 18px; }}
      .hero-top {{ flex-direction: column; gap: 12px; }}
      .hero-title {{ font-size: 20px; }}
      .sync-pill {{ align-self: flex-start; }}
      .stat-value {{ font-size: 19px; }}
    }}
  </style>
</head>
<body>
  <main class="wrap">
    <section class="card hero">
      <div class="eyebrow">Air Cargo · AI Career Radar</div>
      <div class="hero-top">
        <div>
          <h1 class="hero-title">항공화물 AI 채용 레이더</h1>
          <p class="hero-sub">싱가포르항공·project44·CargoAi·cargo.one 공식 공고와 타깃 보드를 한 장에 정리.</p>
        </div>
        <span class="sync-pill" title="마지막 동기화">갱신 {esc(synced_kst)}</span>
      </div>
      <div class="stats">
        <div class="stat">
          <div class="stat-value">{count}</div>
          <div class="stat-label">수집 공고</div>
        </div>
        <div class="stat">
          <div class="stat-value">{official_count}</div>
          <div class="stat-label">공식 채용관</div>
        </div>
        <div class="stat">
          <div class="stat-value">{board_count}</div>
          <div class="stat-label">구인구직 사이트</div>
        </div>
      </div>
      <div class="hero-links">
        <a class="btn-link primary" href="jobs.json">jobs.json API ↗</a>
        <a class="btn-link" href="https://github.com/raion-log/aircargo-radar" target="_blank" rel="noopener noreferrer">GitHub 저장소 ↗</a>
      </div>
    </section>{errors_html}
    <nav class="filters" aria-label="공고 필터">
      {''.join(chip_html)}
    </nav>
    <div class="list-head">
      <h2 class="list-title">수집 공고</h2>
      <span class="list-count" id="visibleCount">{count}건</span>
    </div>
    <section class="job-list" id="jobList">
{list_html}
    </section>
    <div class="empty" id="emptyState" hidden>이 필터에 맞는 공고가 없어.</div>
    <footer class="footer">
      <span>매일 10:25 KST 자동 갱신 · GitHub Actions</span>
      <div class="footer-links">
        <a href="jobs.json">jobs.json</a>
        <a href="https://github.com/raion-log/aircargo-radar" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </footer>
  </main>
  <script>
    (function () {{
      const chips = Array.from(document.querySelectorAll('.chip'));
      const cards = Array.from(document.querySelectorAll('.job'));
      const visibleCount = document.getElementById('visibleCount');
      const emptyState = document.getElementById('emptyState');

      function applyFilter(value) {{
        let visible = 0;
        cards.forEach(function (card) {{
          const kind = card.dataset.kind;
          const companyIndex = card.dataset.companyIndex;
          const show = value === 'all' || value === kind || value === 'company:' + companyIndex;
          card.hidden = !show;
          if (show) visible += 1;
        }});
        visibleCount.textContent = visible + '건';
        emptyState.hidden = visible !== 0;
      }}

      chips.forEach(function (chip) {{
        chip.addEventListener('click', function () {{
          chips.forEach(function (c) {{ c.classList.toggle('active', c === chip); }});
          applyFilter(chip.dataset.filter || 'all');
        }});
      }});
    }})();
  </script>
</body>
</html>
'''


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def main() -> int:
    data = scrape_all()
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    write_atomic(
        JOBS_FILE,
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
    )
    write_atomic(INDEX_FILE, render_index(data))
    print(
        f"synced_at={data['synced_at']} count={data['count']} "
        f"official={data['official_count']} board={data['board_count']} "
        f"errors={len(data['errors'])}"
    )
    for err in data["errors"]:
        print(f"WARN: {err}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
