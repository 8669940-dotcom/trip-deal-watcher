from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from .integrations import (
    GMAIL_CREDENTIALS,
    GMAIL_TOKEN,
    IntegrationError,
    authorize_gmail,
    send_telegram,
    sync_gmail,
)
from .model import KST, TripConfig, load_config
from .sample import run_sample
from .serp import Searches, SerpClient, SerpError, SerpLimit
from .state import Candidate, RunInProgress, State
from .workflow import Result, evaluate, to_notify


class CallsClosed(SerpError):
    pass


def now_kst() -> datetime:
    return datetime.now(KST)


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("1 이상의 정수가 필요합니다.")
    return number


def _candidate_args(parser):
    parser.add_argument("origin", metavar="출발공항")
    parser.add_argument("destination", metavar="목적공항")
    parser.add_argument("outbound", metavar="한국출발일", type=date.fromisoformat)
    parser.add_argument("return_date", metavar="현지귀국편출발일", type=date.fromisoformat)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="여행 특가 확인")
    parser.add_argument("--config", type=Path, default=Path("config/trip.yaml"))
    parser.add_argument("--db", type=Path, default=Path("data/trip-deal-watcher.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sample", help="키 없이 샘플 점검")
    commands.add_parser("schedule", help="Windows 등록용 점검 시간 JSON")
    commands.add_parser("usage", help="이번 KST 월의 로컬 SerpApi 호출 수")
    costs = commands.add_parser("costs", help="저장한 목적지별 현지 비용 조회")
    costs.add_argument("destination", nargs="?", metavar="목적공항")
    costs.add_argument("--days", type=_positive, default=4, help="현지 도착·출국일을 포함한 일수")
    candidate = commands.add_parser("candidate", help="유료 조회 후보")
    actions = candidate.add_subparsers(dest="action", required=True)
    _candidate_args(actions.add_parser("add", help="유력 후보 등록 또는 다시 대기열에 추가"))
    actions.add_parser("list", help="실제 후보와 점검 상태")
    track = commands.add_parser("track", help="무료 Google Flights 추적 목록")
    actions = track.add_subparsers(dest="action", required=True)
    listing = actions.add_parser("list", help="등록한 추적과 권장 일정")
    listing.add_argument("--all-dates", action="store_true", help="짧은 일정 조합도 표시")
    for action in ("add", "activate", "deactivate"):
        _candidate_args(actions.add_parser(action))
    gmail = commands.add_parser("gmail", help="선택형 Gmail 읽기 전용 연동")
    actions = gmail.add_subparsers(dest="action", required=True)
    actions.add_parser("authorize", help="브라우저에서 읽기 권한 동의")
    actions.add_parser("sync", help="읽기 권한으로 가격 하락 알림 확인")
    check = commands.add_parser("check", help="대기 후보를 SerpApi로 점검")
    check.add_argument("--limit", type=_positive, help="이번 실행에서 확인할 후보 수")
    check.add_argument("--scheduled", action="store_true", help="KST 정기 점검 시간만 실행")
    return parser


def _show_costs(config: TripConfig, destination: str | None, days: int) -> int:
    if destination is not None:
        airport = destination.upper()
        if airport not in config.destinations:
            raise ValueError(
                f"{airport}의 비용이 없습니다. config/trip.yaml에 조사 값을 추가하세요."
            )
        destinations = [(airport, config.destinations[airport])]
    else:
        destinations = sorted(config.destinations.items())
    print(f"성인 {config.adults}명 · 현지 {days}일 · 저장된 식비·교통비 추정")
    for airport, details in destinations:
        food, transport = details.group_daily_costs(config.adults, days)
        basis = f"조사일 {details.researched_on}" if details.researched_on else "초기 예시"
        print(f"\n{details.name} ({airport}) · {basis}")
        print(f"  식비 {food[0]:,}~{food[1]:,}원")
        if details.airport_transfer is None:
            print(f"  교통 {transport[0]:,}~{transport[1]:,}원")
        else:
            lower, upper = details.airport_transfer
            print(f"  시내 교통 {transport[0]:,}~{transport[1]:,}원")
            print(f"  공항 왕복 {lower:,}~{upper:,}원")
        if details.other_required is None:
            print("  기타 현지 필수비 추가 확인 필요")
        else:
            airport_upper = details.airport_transfer[1] if details.airport_transfer else 0
            upper = food[1] + transport[1] + airport_upper + details.other_required
            print(f"  기타 현지 필수비 {details.other_required:,}원")
            print(f"  항공·숙박 외 현지 비용 상단 {upper:,}원")
    return 0


def _environment() -> dict[str, str]:
    values = {}
    env_path = Path(".env")
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            name, value = name.strip(), value.strip()
            if not separator or name.startswith("#"):
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            values[name] = value
    return {**values, **os.environ}


def _enabled(environment: dict[str, str], key: str) -> bool:
    return environment.get(key, "").strip().casefold() in {"1", "true", "yes", "on"}


def _display(candidate: Candidate) -> str:
    return f"{candidate.origin} → {candidate.destination} | {candidate.outbound} ~ {candidate.return_date}"


def _upcoming(config: TripConfig, candidate: Candidate) -> bool:
    return candidate.outbound >= now_kst().date() and config.candidate_reason(candidate) is None


def _priority(config: TripConfig, candidate: Candidate) -> bool:
    return any(
        start == candidate.outbound
        and end - candidate.return_date in (timedelta(0), timedelta(days=1))
        for start, end in config.priority
    )


def _suggestions(config: TripConfig, include_short: bool):
    today = now_kst().date()
    for offset in range((config.end - config.start).days + 1):
        start = config.start + timedelta(days=offset)
        if start < today:
            continue
        for delta in range(1, (config.end - start).days + 1):
            for origin in config.origins:
                destinations = config.suggested_routes.get(origin, config.suggested_destinations)
                for destination in destinations:
                    candidate = Candidate(origin, destination, start, start + timedelta(days=delta))
                    if not _priority(config, candidate) and (
                        not include_short
                        or delta
                        not in {nights + d for nights in config.allowed_nights for d in (0, 1)}
                    ):
                        continue
                    if config.candidate_reason(candidate) is None:
                        yield candidate


def _candidate_or_track(args, config: TripConfig, state: State) -> int:
    if args.action == "list" and args.command == "candidate":
        pending = {item.candidate for item in state.pending_candidates()}
        for candidate in state.candidates():
            checked = state.last_result(candidate)
            label = "조회 대기" if candidate in pending else "점검 완료"
            if checked:
                label += f" · 마지막 점검 {checked[0].astimezone(KST):%m/%d %H:%M} KST"
            print(f"{_display(candidate)} | {label}")
        return 0
    if args.action == "list":
        tracks = {track.candidate: track.active for track in state.tracks()}
        print("무료 추적 목록 · 표시 날짜는 한국 출발일과 현지 귀국편 출발일입니다.")
        for candidate in dict.fromkeys((*tracks, *_suggestions(config, args.all_dates))):
            if candidate in tracks:
                label = "사용자가 추적 설정 확인" if tracks[candidate] else "추적 설정 미확인"
            else:
                label = "추천 · 미등록"
            print(f"{_display(candidate)} | {label}")
        return 0

    candidate = Candidate(
        args.origin.upper(), args.destination.upper(), args.outbound, args.return_date
    )
    if args.action != "deactivate":
        reason = config.candidate_reason(candidate)
        if reason:
            raise ValueError(reason)
        if candidate.outbound < now_kst().date():
            raise ValueError("출국일이 지났습니다.")
    if args.command == "candidate":
        added = state.add_candidate(candidate)
        print(f"{_display(candidate)} | {'조회 대기열에 등록' if added else '이미 조회 대기 중'}")
    elif args.action == "add":
        added = state.add_track(candidate)
        print(
            f"{_display(candidate)} | {'추적 설정 미확인으로 목록에 등록' if added else '이미 추적 목록에 등록됨'}"
        )
    elif state.set_track_active(candidate, args.action == "activate"):
        status = "사용자가 추적 설정 확인" if args.action == "activate" else "추적 설정 미확인"
        print(f"{_display(candidate)} | {status}")
    else:
        raise ValueError("track add로 추적 목록에 먼저 등록하세요.")
    return 0


def _sync(config: TripConfig, state: State) -> None:
    examined, added = sync_gmail(
        state, GMAIL_TOKEN, eligible=lambda candidate: _upcoming(config, candidate)
    )
    print(f"Gmail 새 알림 {examined}건 확인 · 후보 {added}건 등록")


def _run_check(args, config: TripConfig, state: State, environment: dict[str, str]) -> int:
    def authorize() -> None:
        if now_kst() >= config.stop_at:
            raise CallsClosed("SerpApi 점검 기간이 종료되었습니다.")

    try:
        authorize()
    except CallsClosed as exc:
        print(exc)
        return 0
    if args.scheduled and not config.in_scheduled_window(now_kst()):
        print("정기 점검 시간과 허용 지연 범위를 벗어나 건너뜁니다.")
        return 0

    exit_code = 0
    with state.run_lock():
        if _enabled(environment, "GMAIL_ENABLED"):
            try:
                _sync(config, state)
            except IntegrationError as exc:
                print(f"Gmail 점검 실패 · {exc}", file=sys.stderr)
                exit_code = 1

        queued = sorted(
            state.pending_candidates(), key=lambda item: not _priority(config, item.candidate)
        )[: args.limit]
        if not queued:
            print("조회 대기 중인 후보가 없습니다.")
            return 1 if _deliver_telegram(state, environment) else exit_code

        client = SerpClient(
            state,
            api_key=environment.get("SERPAPI_API_KEY"),
            monthly_limit=config.monthly_limit,
            cache_ttl=timedelta(minutes=config.cache_minutes),
            authorize=authorize,
            clock=now_kst,
        )
        searches = Searches(
            client,
            config.adults,
            outbound_limit=config.outbound_limit,
            hotel_detail_limit=config.hotel_detail_limit,
            booking_limit=config.booking_limit,
        )
        first = not state.has_results()
        completed = []
        for pending in queued:
            try:
                result = evaluate(config, searches, pending.candidate, now_kst)
            except (SerpLimit, CallsClosed) as exc:
                print(str(exc), file=sys.stderr)
                break
            except SerpError as exc:
                print(f"{_display(pending.candidate)} | {exc}", file=sys.stderr)
                exit_code = 1
                if not environment.get("SERPAPI_API_KEY", "").strip():
                    break
                continue
            completed.append((pending, result))
            if result.status != "eligible":
                print(result.text(), end="\n\n")
        _queue_notifications(config, state, environment, [result for _, result in completed], first)
        for pending, result in completed:
            state.record_result(
                pending.candidate, result.record(), result.searched, pending.version
            )
        month = now_kst().strftime("%Y-%m")
        print(
            f"점검 완료 {len(completed)}건 · 이번 달 호출 "
            f"{state.api_usage(month)}/{config.monthly_limit}회"
        )
        return 1 if _deliver_telegram(state, environment) else exit_code


def _queue_notifications(
    config: TripConfig,
    state: State,
    environment: dict[str, str],
    results: list[Result],
    first: bool,
) -> None:
    console = to_notify(
        config,
        results,
        lambda candidate: state.last_notification(candidate, "console"),
        first,
    )
    for result in console:
        print(result.text(), end="\n\n", flush=True)
        state.record_notification(result.notification_key(), "console", result.total, now_kst())
    if not _enabled(environment, "TELEGRAM_ENABLED"):
        return
    telegram = to_notify(
        config,
        results,
        lambda candidate: state.last_notification(candidate, "telegram"),
        first,
    )
    refreshed = {result.notification_key() for result in results if result.flight}
    for pending in state.pending_telegram():
        if pending.candidate in refreshed:
            state.finish_telegram(pending.candidate, pending.total, None)
    for result in telegram:
        state.queue_telegram(
            result.notification_key(),
            result.total,
            result.text(),
            result.flight.outbound.departure,
        )


def _deliver_telegram(state: State, environment: dict[str, str]) -> bool:
    if not _enabled(environment, "TELEGRAM_ENABLED"):
        return False
    token = environment.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = environment.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("Telegram이 활성화되어 있습니다. 토큰과 대화 ID를 설정하세요.", file=sys.stderr)
        return True
    failed = False
    for pending in state.pending_telegram():
        if now_kst() >= pending.departure:
            state.finish_telegram(pending.candidate, pending.total, None)
        elif send_telegram(pending.text, token, chat):
            state.finish_telegram(pending.candidate, pending.total, now_kst())
        else:
            failed = True
            print(f"{_display(pending.candidate)} | Telegram 전송 실패", file=sys.stderr)
    return failed


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config)
        if args.command == "sample":
            return run_sample(config)
        if args.command == "costs":
            return _show_costs(config, args.destination, args.days)
        if args.command == "schedule":
            print(
                json.dumps(
                    {
                        "times": [slot.strftime("%H:%M") for slot in config.schedule_times],
                        "cutoff_kst": config.cutoff.isoformat(),
                        "stop_kst": config.stop_at.isoformat(),
                        "grace_minutes": config.grace_minutes,
                    }
                )
            )
            return 0
        if args.command == "gmail" and args.action == "authorize":
            authorize_gmail(GMAIL_CREDENTIALS, GMAIL_TOKEN)
            print("Gmail 읽기 전용 권한을 저장했습니다.")
            return 0
        with State(args.db) as state:
            if args.command in {"candidate", "track"}:
                return _candidate_or_track(args, config, state)
            if args.command == "usage":
                month = now_kst().strftime("%Y-%m")
                print(
                    f"{month} KST · SerpApi 로컬 호출 {state.api_usage(month)}/{config.monthly_limit}회"
                )
            if args.command == "gmail":
                _sync(config, state)
            if args.command == "check":
                return _run_check(args, config, state, _environment())
        return 0
    except RunInProgress:
        print("다른 점검이 진행 중이므로 이번 실행은 건너뜁니다.")
        return 0
    except (IntegrationError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error):
        print("로컬 상태 또는 설정 파일을 읽거나 쓸 수 없습니다.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
