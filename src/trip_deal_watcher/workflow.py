from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .model import KST, TripConfig, weekday_count
from .serp import FlightQuote, HotelQuote, Searches, flight_link
from .state import Candidate

Status = Literal["eligible", "over_budget", "review", "unavailable", "excluded"]


def _price(value: int | None) -> str:
    return f"{value:,}원" if value is not None else "추가 확인 필요"


@dataclass(frozen=True)
class Result:
    candidate: Candidate
    status: Status
    reason: str
    searched: datetime
    budget: int
    adults: int
    destination_name: str
    origin_name: str
    flight: FlightQuote | None = None
    hotel: HotelQuote | None = None
    food: tuple[int, int] | None = None
    transport: tuple[int, int] | None = None
    airport_transfer: tuple[int, int] | None = None
    other: int | None = None
    required_baggage: int | None = None
    total: int | None = None

    @property
    def dates(self):
        if self.flight is None:
            return self.candidate.outbound, self.candidate.return_date
        return (
            self.flight.outbound.departure.astimezone(KST).date(),
            self.flight.returning.arrival.astimezone(KST).date(),
        )

    def notification_key(self) -> Candidate:
        start, end = self.dates
        return Candidate(self.candidate.origin, self.candidate.destination, start, end)

    def text(self) -> str:
        start, end = self.dates
        period = f"{start.month}/{start.day}~{end.month}/{end.day}"
        if self.flight is not None:
            period += f" | 휴가 {weekday_count(start, end)}일"
        heading = f"{self.origin_name} → {self.destination_name} | {period}"
        if self.total is not None:
            average = (self.total + self.adults // 2) // self.adults
            heading += f" | {self.adults}인 총액 {_price(self.total)} | 1인 평균 {_price(average)}"
        lines = [
            heading,
            self.reason,
            f"조회 시각 {self.searched.astimezone(KST):%Y-%m-%d %H:%M:%S} KST",
        ]
        if self.flight is not None:
            outbound, returning = self.flight.outbound, self.flight.returning
            nights = (returning.departure.date() - outbound.arrival.date()).days
            lines.extend(
                (
                    (
                        f"출국 {outbound.origin} {outbound.departure:%m/%d %H:%M %Z} → "
                        f"{outbound.destination} {outbound.arrival:%m/%d %H:%M %Z}"
                    ),
                    (
                        f"귀국 {returning.origin} {returning.departure:%m/%d %H:%M %Z} → "
                        f"{returning.destination} {returning.arrival:%m/%d %H:%M KST}"
                    ),
                    f"숙박 {nights}박, {outbound.arrival:%m/%d}~{returning.departure:%m/%d}",
                    f"조회 항공료 {_price(self.flight.price)} · {self.flight.price_evidence}",
                    f"위탁수하물 {self.flight.baggage} · 예산에 반영 {_price(self.required_baggage)}",
                    f"항공 필수 추가금 {_price(self.flight.mandatory_extra)}",
                )
            )
        if self.hotel is not None:
            lines.append(
                f"조회 숙박비 {_price(self.hotel.price)} · {self.hotel.name} · 전 일정 세금 포함"
            )
        elif self.flight is not None:
            lines.append("조회 숙박비 추가 확인 필요")
        if self.food is not None and self.transport is not None:
            transport_label = "시내 교통비" if self.airport_transfer is not None else "교통비"
            lines.extend(
                (
                    f"추정 식비 {_price(self.food[0])}~{_price(self.food[1])}",
                    f"추정 {transport_label} {_price(self.transport[0])}~{_price(self.transport[1])}",
                )
            )
        if self.airport_transfer is not None:
            lower, upper = self.airport_transfer
            lines.append(f"추정 공항 왕복 교통비 {_price(lower)}~{_price(upper)}")
        if self.flight is not None:
            lines.append(f"기타 현지 필수비 {_price(self.other)}")
        lines.append(
            f"항공 검색 {self.flight.link if self.flight else flight_link(self.candidate, self.adults)}"
        )
        if self.hotel is not None:
            lines.append(f"숙소 검색 {self.hotel.link}")
        return "\n".join(lines)

    def record(self) -> dict:
        return {
            "status": self.status,
            "total_krw": self.total,
            "start_kst": self.dates[0].isoformat() if self.flight else None,
            "end_kst": self.dates[1].isoformat() if self.flight else None,
            "text": self.text(),
        }


def evaluate(
    config: TripConfig,
    searches: Searches,
    candidate: Candidate,
    clock: Callable[[], datetime],
) -> Result:
    destination = config.destinations.get(candidate.destination)
    common = {
        "candidate": candidate,
        "budget": config.budget,
        "adults": config.adults,
        "destination_name": destination.name if destination else candidate.destination,
        "origin_name": {"ICN": "인천", "CJJ": "청주"}.get(candidate.origin, candidate.origin),
    }
    reason = config.candidate_reason(candidate)
    if reason:
        return Result(**common, status="excluded", reason=reason, searched=clock())
    if candidate.outbound < clock().astimezone(KST).date():
        return Result(**common, status="excluded", reason="출국일 경과", searched=clock())
    if destination is None:
        return Result(
            **common,
            status="review",
            searched=clock(),
            reason="추가 확인 필요 · 목적지의 호텔 검색어와 식비·교통비를 설정하세요.",
        )

    quotes = searches.flights(
        candidate,
        lambda outbound: config.outbound_ok(candidate, outbound, clock()),
        lambda outbound, returning: config.roundtrip_ok(candidate, outbound, returning),
    )
    if not quotes:
        return Result(
            **common,
            status="unavailable",
            searched=clock(),
            reason="검색 범위에서 출발 시각·여행 기간·휴가 기준을 충족하는 왕복편을 찾지 못했습니다.",
        )
    results = []
    stays = {}
    for flight in quotes:
        checkin, checkout = flight.outbound.arrival.date(), flight.returning.departure.date()
        days = (checkout - checkin).days + 1
        food, transport = destination.group_daily_costs(config.adults, days)
        airport_transfer = destination.airport_transfer
        required_baggage = flight.baggage_fee if config.checked_bag_required else 0
        details = {
            **common,
            "flight": flight,
            "food": food,
            "transport": transport,
            "airport_transfer": airport_transfer,
            "other": destination.other_required,
            "required_baggage": required_baggage,
        }
        required = (
            flight.price,
            flight.mandatory_extra,
            destination.other_required,
            required_baggage,
        )
        if any(item is None for item in required):
            results.append(
                Result(
                    **details,
                    status="review",
                    searched=clock(),
                    reason="추가 확인 필요 · 항공료 단위, 수하물 또는 필수 추가금이 확인되지 않았습니다.",
                )
            )
            continue
        if (checkin, checkout) not in stays:
            stays[checkin, checkout] = searches.hotels(
                destination.hotel_query,
                checkin,
                checkout,
                departure=flight.outbound.departure,
            )
        hotel = stays[checkin, checkout]
        if hotel is None:
            results.append(
                Result(
                    **details,
                    status="review",
                    searched=clock(),
                    reason="추가 확인 필요 · 숙소의 성인 투숙 인원과 세금 포함 전 일정 요금이 확인되지 않았습니다.",
                )
            )
            continue
        total = sum(required) + hotel.price + food[1] + transport[1]
        if airport_transfer is not None:
            total += airport_transfer[1]
        eligible = total <= config.budget
        label = "예산 이내" if eligible else "예산 초과"
        results.append(
            Result(
                **details,
                hotel=hotel,
                total=total,
                searched=clock(),
                status="eligible" if eligible else "over_budget",
                reason=f"{label} · 예산 {_price(config.budget)} · 조회가와 추정치 기준",
            )
        )
    return min(
        results,
        key=lambda result: (
            result.status == "review",
            result.total if result.total is not None else float("inf"),
            result.dates not in config.priority,
        ),
    )


def to_notify(
    config: TripConfig,
    results: list[Result],
    last: Callable[[Candidate], int | None],
    first: bool,
) -> list[Result]:
    eligible = {}
    for result in results:
        if result.status != "eligible" or result.total is None:
            continue
        key = result.notification_key()
        prior = last(key)
        if prior is not None and prior - result.total < config.price_drop:
            continue
        if key not in eligible or result.total < eligible[key].total:
            eligible[key] = result
    ordered = sorted(eligible.values(), key=lambda result: result.total)
    return ordered[: config.first_limit] if first else ordered
