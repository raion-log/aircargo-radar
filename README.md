# aircargo-radar

항공화물·물류 AI 채용 공고를 매일 자동 수집해 GitHub Pages로 배포하는 레이더.

- **요약 위젯**: https://raion-log.github.io/aircargo-radar/
- **JSON API**: https://raion-log.github.io/aircargo-radar/jobs.json

## 수집 소스

- Singapore Airlines AI/IT 채용 검색
- project44 Greenhouse 공식 ATS
- CargoAi career 페이지
- cargo.one Ashby 채용 보드
- 포트로직스 · Freightos Built In · LinkedIn Jobs 큐레이션 링크

## 자동 갱신

`.github/workflows/sync.yml`이 매일 **10:25 KST** (`25 1 * * *` UTC)와 수동 실행(`workflow_dispatch`)으로 `scripts/fetch_jobs.py`를 실행하고, 변경이 있으면 `docs/jobs.json`과 `docs/index.html`을 커밋·푸시한다.

## 로컬 실행

```bash
python3 scripts/fetch_jobs.py
```

표준 라이브러리만 사용한다.

## jobs.json 구조

```json
{
  "synced_at": "2026-12-20T...Z",
  "count": 28,
  "official_count": 25,
  "board_count": 3,
  "errors": [],
  "jobs": [
    {
      "id": "sq_...",
      "company": "Singapore Airlines (AI/IT)",
      "source": "careers.singaporeair.com",
      "source_type": "공식 채용관",
      "title": "...",
      "location": "Singapore (본사)",
      "comp": "...",
      "upside": "...",
      "summary": "...",
      "url": "https://...",
      "deadline": "2026-12-31",
      "deadline_note": "",
      "posted": "2026-11-01"
    }
  ]
}
```

- `deadline`: 공고에 적힌 지원 마감일(YYYY-MM-DD). Greenhouse `application_deadline`, Ashby `applicationDeadline`, 또는 본문의 "Application deadline / Apply by / 마감일" 옆 날짜에서 읽는다. 없으면 빈 문자열.
- `deadline_note`: 마감일이 없을 때 그 이유(예: `상시 채용`, `공고에 마감일 없음`). 마감일이 있으면 빈 문자열.
- `posted`: 공고 게시일(있는 소스만).
