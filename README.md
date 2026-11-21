# trip-deal-watcher

## 처음 실행하는 5분 가이드

Google Flights에 로그인하고 **왕복 → 성인 3명 → 출발·도착 공항 → 출국일·현지 귀국편 출발일**을 선택한 뒤, 검색 결과에서 해당 날짜의 **가격 추적**을 직접 켭니다. 인천과 청주는 별도 검색으로 등록하세요. [Google 항공편 가격 추적 도움말](https://support.google.com/travel/answer/6235879?hl=ko)

Windows에서 Python 3.14.6으로 검증했습니다. PowerShell을 열고 이 저장소 루트에서 실행합니다.

1. 프로젝트 전용 Python 환경을 준비합니다.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   `python` 명령이 없고 Python Install Manager로 3.14가 설치된 PC에서는 첫 줄을 아래 명령으로 실행합니다.

   ```powershell
   & (Join-Path $env:LOCALAPPDATA 'Python\pythoncore-3.14-64\python.exe') -m venv .venv
   ```

2. 샘플로 조회부터 알림 판정까지 확인합니다. 샘플은 가상의 항공·숙소 응답으로 실행됩니다.

   ```powershell
   .\.venv\Scripts\python.exe -m trip_deal_watcher sample
   ```

3. 가격 인하 메일을 받았거나 직접 확인할 노선을 후보로 등록합니다. 아래 다낭 일정은 명령 사용 예시입니다. 마지막 날짜에는 현지에서 한국행 항공편이 출발하는 날짜를 입력하세요.

   ```powershell
   .\.venv\Scripts\python.exe -m trip_deal_watcher candidate add ICN DAD 2026-12-03 2026-12-06
   ```

4. `.env.example`을 `.env`로 복사하고 `SERPAPI_API_KEY`에 본인 키를 넣은 뒤, 후보 한 건을 실조회합니다. 한 후보를 평가하는 데 출국편, 귀국편, 숙소 등 여러 API 요청이 필요할 수 있습니다.

   ```powershell
   if (-not (Test-Path -LiteralPath '.env')) {
       Copy-Item -LiteralPath '.env.example' -Destination '.env'
   }
   notepad.exe .env
   .\.venv\Scripts\python.exe -m trip_deal_watcher check --limit 1
   ```

5. 매일 08:00·20:00 KST에 점검하려면 작업 스케줄러에 등록합니다.

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Register-TripDealWatcher.ps1
   ```

   작업 등록 없이 시간을 확인하려면 명령 끝에 `-WhatIf`를 붙입니다. 위 실행 옵션은 해당 PowerShell 프로세스에만 적용됩니다.

VS Code에서는 이 폴더를 열고 **터미널 → 작업 실행**에서 **여행 특가 · 샘플 점검**이나 **여행 특가 · 실제 후보 1건 조회**를 실행할 수 있습니다. 권장 확장 ID는 `ms-python.python`, `charliermarsh.ruff`입니다.

## 가격 추적 목록

아래는 우선 확인할 수 있는 날짜 조합입니다. Google Flights에서는 현지 귀국편 **출발일**로 왕복을 검색합니다. 실제 한국 도착일은 귀국편 확인 후 판정합니다.

| 출발 공항 | 출국일 | 현지 귀국편 출발일 예시 | Google Flights에서 직접 켰는지 |
| --- | --- | --- | --- |
| ICN | 2026-12-03 | 2026-12-07 | ☐ |
| ICN | 2026-12-04 | 2026-12-08 | ☐ |
| CJJ | 2026-12-03 | 2026-12-07 | ☐ |
| CJJ | 2026-12-04 | 2026-12-08 | ☐ |

목적지까지 포함한 조합을 로컬 목록에 저장하고, 본인 Google 계정에서 가격 추적을 켠 뒤 활성 상태를 표시합니다.

```powershell
.\.venv\Scripts\python.exe -m trip_deal_watcher track add ICN DAD 2026-12-03 2026-12-07
.\.venv\Scripts\python.exe -m trip_deal_watcher track activate ICN DAD 2026-12-03 2026-12-07
.\.venv\Scripts\python.exe -m trip_deal_watcher track list
```

`track activate`는 사용자가 확인한 상태를 로컬에 기록합니다. `track list --all-dates`는 조건에 맞는 짧은 일정도 표시합니다. SerpApi 점검은 `candidate add`로 등록했거나 Gmail에서 가격 인하가 확인된 후보를 대상으로 실행됩니다. 실제 대기 상태는 `candidate list`에서 확인합니다.

## 여행 조건과 비용 계산

- 날짜, 출발·제외 공항, 우선 일정, 예산, 점검 시간과 월 호출 상한은 `config/trip.yaml`에서 관리합니다. 한국 출발과 한국 도착이 2026년 12월 2~9일에 들어오고, 양 끝을 포함한 평일이 3일 이하여야 합니다. 한국에 다음 날 도착하는 비행편은 그 도착일을 적용합니다. [여행 설정](config/trip.yaml)
- 전체 예산은 성인 3인 합계 300만 원입니다. 목적지별 식비·시내 교통은 1인 1일 범위의 상단을 현지 전체 일정에 적용합니다. `airport_transfer_group_krw`의 공항 왕복과 `other_required_group_krw`의 기타 필수비는 일행 전 일정 기준으로 한 번 합산합니다. 공항 왕복 항목이 없는 초기 설정은 기존 교통비를 그대로 사용합니다. 위탁수하물이 필요하면 `checked_bag_required: true`로 설정합니다. [경비 조사 근거](docs/destination-cost-research.md)
- 항공은 성인 3명 왕복·원화로 조회합니다. 귀국편 응답에 인원·통화·왕복 유형이 확인되면 해당 운임을 일행 전체 금액으로 한 번만 반영합니다. 당일 출국 후보는 출국편 응답에서 실제 출발 시각을 확인하고, 출발 전인 항공편에 대해서만 후속 요청을 보냅니다. [SerpApi Google Flights](https://serpapi.com/google-flights-api), [Google Flights 왕복 총액](https://support.google.com/travel/answer/2475306)
- 날짜와 휴가 조건을 통과한 항공편에 대해 현지 도착일부터 귀국편 출발일까지의 숙소를 조회합니다. 성인 투숙 인원과 세금·수수료를 포함한 전 일정 금액이 같은 요금 항목에서 확인되어야 숙박비에 반영합니다. [SerpApi Google Hotels](https://serpapi.com/google-hotels-api), [SerpApi 숙소 상세 응답](https://serpapi.com/google-hotels-property-details)
- 검색 링크에서 최종 좌석, 객실과 요금을 다시 확인하세요. 콘솔은 조회한 항공·숙박비와 추정한 식비·교통비, 3인 합계와 1인 평균을 표시합니다.
- SQLite는 후보, 조회 이력과 마지막 알림 금액을 저장합니다. 첫 점검은 예산 안에 드는 후보 중 저렴한 최대 3건을 알려주고, 이후 새 적격 후보 또는 마지막 알림보다 3인 합계가 5만 원 이상 낮아진 후보를 알려줍니다.
- 동일 API 요청은 캐시를 사용합니다. 월 한도는 출국편, 귀국편, 숙소 등 각 네트워크 요청 전에 점검합니다. 로컬 집계에는 실패·시간 초과도 포함될 수 있습니다. SerpApi에서는 성공한 검색을 차감하므로 계정 사용량은 대시보드에서 확인합니다. [SerpApi 검색 차감 기준](https://serpapi.com/faq/general)

```powershell
.\.venv\Scripts\python.exe -m trip_deal_watcher usage
```

## 저장한 목적지 경비 보기

`costs`는 `config/trip.yaml`에 저장한 추정치를 키 없이 조회합니다. 공항 코드를 생략하면 조사한 도시와 초기 예시를 모두 표시합니다. 항공·숙박 견적은 같은 일정과 인원으로 확인한 뒤 더합니다.

```powershell
.\.venv\Scripts\python.exe -m trip_deal_watcher costs NGO --days 4
.\.venv\Scripts\python.exe -m trip_deal_watcher costs --days 5
```

새 도시를 추가할 때는 공식 요금·메뉴와 인원·세금 단위를 확인해 YAML에 저장하고, 근거와 조사일을 문서에 적습니다. 날짜가 있는 개인 추천 보고서는 `results/`에서 확인합니다. [목적지별 경비 조사](docs/destination-cost-research.md)

## 선택 설정

### Gmail 가격 인하 메일

1. Google Cloud에서 Gmail API를 사용 설정하고, OAuth **데스크톱 앱** 클라이언트 JSON을 `data/gmail-credentials.json`에 저장합니다. OAuth 동의 화면이 테스트 상태라면 사용하는 Google 계정을 테스트 사용자로 추가합니다. [Gmail API Python 빠른 시작](https://developers.google.com/workspace/gmail/api/quickstart/python)
2. 선택 의존성을 설치하고, 다음 명령으로 본인 Google 계정의 읽기 전용 접근을 승인합니다. 토큰은 `data/gmail-token.json`에 저장됩니다.

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -e '.[gmail]'
   .\.venv\Scripts\python.exe -m trip_deal_watcher gmail authorize
   .\.venv\Scripts\python.exe -m trip_deal_watcher gmail sync
   ```

3. 정기 점검에도 Gmail 동기화를 포함하려면 `.env`에 `GMAIL_ENABLED=1`을 설정합니다.

수신 메일에서 Google Flights 발신자, 가격 인하 문구, 두 공항 코드와 두 날짜가 확인되고 활성 추적 목록의 한 건과 일치할 때만 후보에 넣습니다. 동일 메일 ID는 한 번만 처리합니다. 날짜 또는 공항 코드가 생략된 메일은 확인 후 `candidate add`로 등록할 수 있습니다.

### Telegram 알림

BotFather에서 만든 봇과 알림 받을 대화의 ID를 준비합니다. 개인 대화에서는 먼저 봇을 열고 **시작**을 누릅니다. `.env`에 `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ENABLED=1`을 설정하면 적격 알림을 Telegram에도 보냅니다. Telegram이 성공 응답을 보낸 뒤 그 채널의 마지막 알림 금액을 기록합니다. 전송이 실패하면 알림을 로컬에 보관하고, 이후 활성화된 `check`에서 기존 조회 결과로 재시도합니다. [Telegram Bot API 도움말](https://core.telegram.org/bots/api#sendmessage)

## Windows 정기 점검

- 작업은 등록한 Windows 계정이 로그인되어 있고 PC가 실행 중일 때 작동합니다. PC 전원이 꺼져 있거나 로그아웃 상태이면 실행이 늦어지거나 건너뛸 수 있습니다. 작업 스케줄러는 시작 가능한 시점에 지연 실행을 시도합니다. 예약 시각을 15분 넘겨 시작했거나 유료 조회 마감 시각을 지난 실행은 건너뜁니다. 허용 시간을 `config/trip.yaml`의 `schedule.grace_minutes`에서 조정할 수 있습니다. [Windows 작업 스케줄러 지연 실행](https://learn.microsoft.com/en-us/windows/win32/taskschd/tasksettings-startwhenavailable)
- 2026년 12월 8일 20:00 KST가 마지막 유료 점검입니다. 마지막 점검 분인 20:00:00~20:00:59에 시작하는 요청만 허용합니다. 20:01부터는 지연 실행과 진행 중인 점검의 후속 요청도 차단합니다.
- 실행 설정을 수정했다면 같은 프로젝트에서 등록 스크립트를 다시 실행합니다. 최신 예약 실행의 콘솔 결과와 오류는 각각 `data/logs/scheduler.out.log`와 `data/logs/scheduler.error.log`에서 볼 수 있습니다.
- 작업 스케줄러 등록을 해제하려면 아래 명령을 실행합니다.

  ```powershell
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Unregister-TripDealWatcher.ps1
  ```

## 로컬 검증

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

`.env`, OAuth 파일, 메일, 조회 응답과 SQLite 상태 파일은 로컬에 보관합니다.
