from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import airportsdata
import yaml

if TYPE_CHECKING:
    from .serp import Leg
    from .state import Candidate

KST = ZoneInfo("Asia/Seoul")


@cache
def airports() -> dict:
    return airportsdata.load("IATA")


def airport_timezone(iata: str) -> ZoneInfo:
    return ZoneInfo(airports()[iata]["tz"])


def weekday_count(start: date, end: date) -> int:
    return sum(
        (start + timedelta(days=offset)).weekday() < 5 for offset in range((end - start).days + 1)
    )


def _integer(value: object, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError("정수 값이 설정 범위를 벗어났습니다.")
    return value


def _range(value: list) -> tuple[int, int]:
    lower, upper = map(_integer, value)
    if lower > upper:
        raise ValueError("비용 범위의 하단은 상단보다 클 수 없습니다.")
    return lower, upper


@dataclass(frozen=True)
class Destination:
    name: str
    hotel_query: str
    food: tuple[int, int]
    transport: tuple[int, int]
    other_required: int | None
    airport_transfer: tuple[int, int] | None = None
    researched_on: date | None = None

    def group_daily_costs(self, adults: int, days: int) -> tuple[tuple[int, int], tuple[int, int]]:
        scale = adults * days
        return (self.food[0] * scale, self.food[1] * scale), (
            self.transport[0] * scale,
            self.transport[1] * scale,
        )


@dataclass(frozen=True)
class TripConfig:
    start: date
    end: date
    origins: tuple[str, ...]
    adults: int
    budget: int
    max_weekdays: int
    allowed_nights: tuple[int, ...]
    priority: tuple[tuple[date, date], ...]
    excluded_countries: frozenset[str]
    excluded_subdivisions: dict[str, frozenset[str]]
    excluded_airports: frozenset[str]
    schedule_times: tuple[time, ...]
    cutoff: datetime
    grace_minutes: int
    monthly_limit: int
    cache_minutes: int
    outbound_limit: int
    booking_limit: int
    hotel_detail_limit: int
    first_limit: int
    price_drop: int
    checked_bag_required: bool
    destinations: dict[str, Destination]
    suggested_destinations: tuple[str, ...]
    suggested_routes: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def excluded(self, iata: str) -> bool:
        if iata in self.excluded_airports:
            return True
        airport = airports()[iata]
        country = airport["country"]
        return country in self.excluded_countries or airport[
            "subd"
        ].casefold() in self.excluded_subdivisions.get(country, ())

    def candidate_reason(self, candidate: Candidate) -> str | None:
        if candidate.origin not in self.origins:
            return "설정에 없는 출발 공항입니다."
        try:
            if self.excluded(candidate.destination):
                return "제외 목적지입니다."
            zone = airport_timezone(candidate.destination)
        except (KeyError, ZoneInfoNotFoundError):
            return "시간대를 확인할 수 있는 목적지 IATA 공항 코드가 필요합니다."
        if candidate.origin == candidate.destination:
            return "출발지와 목적지는 달라야 합니다."
        if not self.start <= candidate.outbound <= self.end:
            return "한국 출발일이 여행 가능 기간 밖입니다."
        earliest_arrival = datetime.combine(candidate.return_date, time.min, zone).astimezone(KST)
        if candidate.return_date <= candidate.outbound or earliest_arrival.date() > self.end:
            return "현지 귀국편 출발일이 여행 가능 기간과 맞지 않습니다."
        if weekday_count(candidate.outbound, earliest_arrival.date()) > self.max_weekdays:
            return "현지 귀국편 출발일만으로도 휴가 한도를 초과합니다."
        return None

    def outbound_ok(self, candidate: Candidate, outbound: Leg, now: datetime) -> bool:
        departure = outbound.departure.astimezone(KST)
        return (
            outbound.origin == candidate.origin
            and outbound.destination == candidate.destination
            and departure.date() == candidate.outbound
            and departure > now
            and outbound.arrival > outbound.departure
        )

    def roundtrip_ok(self, candidate: Candidate, outbound: Leg, returning: Leg) -> bool:
        if (
            returning.origin != candidate.destination
            or returning.destination != candidate.origin
            or returning.departure.date() != candidate.return_date
            or not outbound.arrival < returning.departure < returning.arrival
        ):
            return False
        start = outbound.departure.astimezone(KST).date()
        end = returning.arrival.astimezone(KST).date()
        nights = (returning.departure.date() - outbound.arrival.date()).days
        return (
            self.start <= start <= end <= self.end
            and weekday_count(start, end) <= self.max_weekdays
            and nights > 0
            and ((start, end) in self.priority or nights in self.allowed_nights)
        )

    @property
    def stop_at(self) -> datetime:
        return self.cutoff + timedelta(minutes=1)

    def in_scheduled_window(self, now: datetime) -> bool:
        if now >= self.stop_at:
            return False
        now = now.astimezone(KST)
        return any(
            timedelta(0)
            <= now - datetime.combine(now.date(), slot, KST)
            < timedelta(minutes=self.grace_minutes)
            for slot in self.schedule_times
        )


def load_config(path: Path) -> TripConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        travel, schedule = raw["travel"], raw["schedule"]
        api, alerts, costs = raw["serpapi"], raw["alerts"], raw["costs"]
        cutoff = datetime.fromisoformat(schedule["cutoff_kst"])
        if cutoff.utcoffset() != timedelta(hours=9) or cutoff.second or cutoff.microsecond:
            raise ValueError("cutoff_kst에는 분 단위 시각과 +09:00 오프셋이 필요합니다.")
        destinations = {
            iata: Destination(
                entry["name"],
                entry["hotel_query"],
                _range(entry["food_daily_per_adult_krw"]),
                _range(entry["transport_daily_per_adult_krw"]),
                _integer(entry["other_required_group_krw"])
                if entry.get("other_required_group_krw") is not None
                else None,
                airport_transfer=_range(entry["airport_transfer_group_krw"])
                if entry.get("airport_transfer_group_krw") is not None
                else None,
                researched_on=date.fromisoformat(str(entry["researched_on"]))
                if entry.get("researched_on") is not None
                else None,
            )
            for iata, entry in costs["destinations"].items()
        }
        required = costs["checked_bag_required"]
        if type(required) is not bool:
            raise ValueError("checked_bag_required는 true 또는 false여야 합니다.")
        config = TripConfig(
            date.fromisoformat(str(travel["start"])),
            date.fromisoformat(str(travel["end"])),
            tuple(travel["origins"]),
            _integer(travel["adults"], 1),
            _integer(travel["budget_krw"], 1),
            _integer(travel["max_weekdays"]),
            tuple(_integer(nights, 1) for nights in travel["allowed_nights"]),
            tuple(
                tuple(date.fromisoformat(str(day)) for day in pair) for pair in travel["priority"]
            ),
            frozenset(travel["excluded_countries"]),
            {
                country: frozenset(name.casefold() for name in values)
                for country, values in travel["excluded_subdivisions"].items()
            },
            frozenset(
                iata for airports_ in travel["excluded_airports"].values() for iata in airports_
            ),
            tuple(time.fromisoformat(slot) for slot in schedule["times"]),
            cutoff,
            _integer(schedule["grace_minutes"], 1),
            _integer(api["monthly_limit"]),
            _integer(api["cache_minutes"]),
            _integer(api["outbound_limit"], 1),
            _integer(api["booking_limit"]),
            _integer(api["hotel_detail_limit"]),
            _integer(alerts["first_limit"], 1),
            _integer(alerts["price_drop_krw"], 1),
            required,
            destinations,
            tuple(costs["suggested_destinations"]),
            {origin: tuple(routes) for origin, routes in costs.get("suggested_routes", {}).items()},
        )
        if config.start > config.end or not config.origins or not config.schedule_times:
            raise ValueError("여행 가능 기간, 출발 공항, 점검 시각을 확인하세요.")
        if any(slot.tzinfo or slot.second or slot.microsecond for slot in config.schedule_times):
            raise ValueError("점검 시각은 KST 기준 HH:MM 형식으로 입력하세요.")
        if any(airports()[iata]["country"] != "KR" for iata in config.origins):
            raise ValueError("출발 공항은 국내 공항이어야 합니다.")
        if any(
            len(pair) != 2 or not config.start <= pair[0] <= pair[1] <= config.end
            for pair in config.priority
        ):
            raise ValueError("우선 일정은 여행 가능 기간 안의 출국일과 귀국일 쌍이어야 합니다.")
        return config
    except (OSError, KeyError, TypeError, ValueError, AttributeError, yaml.YAMLError) as exc:
        raise ValueError("여행 설정 파일의 경로와 날짜·공항·비용 형식을 확인하세요.") from exc
