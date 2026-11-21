from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from http.client import HTTPException, HTTPSConnection
from itertools import pairwise
from urllib.parse import parse_qsl, quote, urlencode, urlsplit
from zoneinfo import ZoneInfoNotFoundError

from .model import KST, airport_timezone
from .state import Candidate, State

Json = dict[str, object]
Parameters = dict[str, str | int]


class SerpError(RuntimeError):
    """A search failure that can be reported without request data."""


class SerpLimit(SerpError):
    """The local attempt cap or the provider's request limit was reached."""


class SerpClient:
    def __init__(
        self,
        state: State,
        *,
        api_key: str | None,
        monthly_limit: int,
        cache_ttl: timedelta,
        authorize: Callable[[], None],
        clock: Callable[[], datetime],
        transport: Callable[[Parameters], Json] | None = None,
    ):
        self.state = state
        self._api_key = (api_key or "").strip()
        self.monthly_limit = monthly_limit
        self.cache_ttl = cache_ttl
        self.authorize = authorize
        self.clock = clock
        self.transport = transport or self._request

    def search(self, params: Parameters, *, departure: datetime | None = None) -> Json:
        now = self._authorized_time(departure)
        cache_key = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
        cached = self.state.get_cache(cache_key, now, self.cache_ttl)
        if cached is not None:
            return cached
        if not self._api_key:
            raise SerpError("SERPAPI_API_KEY 환경변수가 비어 있습니다.")

        now = self._authorized_time(departure)
        month = now.astimezone(KST).strftime("%Y-%m")
        # Reserve before sending. A failed or interrupted request can still have
        # reached the provider, so the local limit counts every remote attempt.
        if not self.state.reserve_call(month, self.monthly_limit):
            raise SerpLimit(f"SerpApi 월별 호출 상한({self.monthly_limit}회)에 도달했습니다.")
        self._authorized_time(departure)
        response = self.transport(params)
        metadata = _mapping(response.get("search_metadata"))
        if metadata.get("status") not in (None, "Success"):
            raise SerpError("SerpApi 검색 결과를 가져오지 못했습니다.")
        if response.get("error") and metadata.get("status") != "Success":
            raise SerpError("SerpApi 검색 결과를 가져오지 못했습니다.")
        response = _redact(response, self._api_key)
        self.state.put_cache(cache_key, now, response)
        return response

    def _authorized_time(self, departure: datetime | None) -> datetime:
        self.authorize()
        now = self.clock()
        if departure is not None and now >= departure:
            raise SerpError("선택한 출국편이 이미 출발했습니다.")
        return now

    def _request(self, params: Parameters) -> Json:
        # The Search REST API requires an api_key query parameter. The request
        # target stays inside the HTTPS connection and is never used in errors.
        connection = HTTPSConnection("serpapi.com", timeout=30)
        try:
            connection.request(
                "GET",
                "/search.json?" + urlencode({**params, "api_key": self._api_key}),
                headers={"Accept": "application/json"},
            )
            with connection.getresponse() as response:
                if response.status == 429:
                    raise SerpLimit("SerpApi 계정의 호출 한도 또는 시간당 제한에 도달했습니다.")
                if response.status != 200:
                    raise SerpError(f"SerpApi가 HTTP {response.status} 응답을 반환했습니다.")
                payload = json.load(response)
        except (OSError, HTTPException, UnicodeError, ValueError):
            raise SerpError("SerpApi 연결 또는 응답 처리에 실패했습니다.") from None
        finally:
            connection.close()
        if not isinstance(payload, dict):
            raise SerpError("SerpApi 응답 형식을 확인할 수 없습니다.")
        return payload


def _redact(value, secret: str):
    if isinstance(value, dict):
        return {key: _redact(item, secret) for key, item in value.items() if key != "api_key"}
    if isinstance(value, list):
        return [_redact(item, secret) for item in value]
    if isinstance(value, str):
        return value.replace(secret, "[삭제됨]").replace(quote(secret, safe=""), "[삭제됨]")
    return value


def _mapping(value: object) -> Json:
    return value if isinstance(value, dict) else {}


def _rows(value: object) -> list[Json]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _strings(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _won(value: object) -> int | None:
    if type(value) is int and value >= 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 0:
        return math.ceil(value)
    return None


def _matches(value: object, expected: str | int) -> bool:
    return type(value) in (int, str) and str(value) == str(expected)


def _google_search(query: str) -> str:
    return "https://www.google.com/search?" + urlencode({"q": query})


def flight_link(candidate: Candidate, adults: int) -> str:
    return _google_search(
        f"Google Flights {candidate.origin} {candidate.destination} "
        f"{candidate.outbound} {candidate.return_date} 성인 {adults}명 왕복"
    )


def _direct_flight_link(response: Json, fallback: str) -> str:
    value = _mapping(response.get("search_metadata")).get("google_flights_url")
    if not isinstance(value, str):
        return fallback
    try:
        url = urlsplit(value)
        params = dict(parse_qsl(url.query))
    except ValueError:
        return fallback
    if url.scheme != "https" or url.netloc not in {"www.google.com", "google.com"}:
        return fallback
    if url.path != "/travel/flights" or not params.get("tfs"):
        return fallback
    allowed = {"hl", "gl", "curr", "tfs", "tfu"}
    return "https://www.google.com/travel/flights?" + urlencode(
        {key: value for key, value in params.items() if key in allowed}
    )


@dataclass(frozen=True)
class Leg:
    origin: str
    destination: str
    departure: datetime
    arrival: datetime
    flight_numbers: tuple[str, ...] = ()
    requires_airport_transfer: bool = False


@dataclass(frozen=True)
class FlightQuote:
    outbound: Leg
    returning: Leg
    price: int | None
    price_evidence: str
    baggage: str
    link: str
    checked_bag_included: bool | None = None
    baggage_fee: int | None = None
    mandatory_extra: int | None = 0


@dataclass(frozen=True)
class HotelQuote:
    name: str
    price: int
    link: str


def _leg(option: Json) -> Leg | None:
    segments = option.get("flights")
    if not isinstance(segments, list) or not segments:
        return None
    legs = []
    for segment in segments:
        row = _mapping(segment)
        outgoing = _mapping(row.get("departure_airport"))
        incoming = _mapping(row.get("arrival_airport"))
        origin = outgoing.get("id")
        destination = incoming.get("id")
        departure = outgoing.get("time")
        arrival = incoming.get("time")
        if not all(isinstance(value, str) for value in (origin, destination, departure, arrival)):
            return None
        try:
            # SerpApi displays local times at each airport, including date changes.
            departure_at = _local_time(departure, origin)
            arrival_at = _local_time(arrival, destination)
        except (ValueError, KeyError, ZoneInfoNotFoundError):
            return None
        if arrival_at <= departure_at or (legs and departure_at < legs[-1].arrival):
            return None
        number = row.get("flight_number")
        numbers = (number,) if isinstance(number, str) and number else ()
        legs.append(Leg(origin, destination, departure_at, arrival_at, numbers))
    return Leg(
        legs[0].origin,
        legs[-1].destination,
        legs[0].departure,
        legs[-1].arrival,
        tuple(number for leg in legs for number in leg.flight_numbers),
        any(before.destination != after.origin for before, after in pairwise(legs)),
    )


def _local_time(value: str, airport: str) -> datetime:
    stamp = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?"
    if not re.fullmatch(stamp, value):
        raise ValueError("Invalid airport date/time")
    time = datetime.fromisoformat(value)
    zone = airport_timezone(airport)
    if time.tzinfo is not None:
        return time.astimezone(zone)
    local = time.replace(tzinfo=zone)
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("Ambiguous airport date/time")
    return local


def _flight_options(response: Json) -> list[Json]:
    return _rows(response.get("best_flights")) + _rows(response.get("other_flights"))


def _fare(response: Json, option: Json, adults: int) -> tuple[int | None, str]:
    params = _mapping(response.get("search_parameters"))
    # SerpApi presents itinerary.price as the total under the given search,
    # and Google Flights displays total cost after selecting passenger count.
    if (
        _matches(params.get("adults"), adults)
        and params.get("currency") == "KRW"
        and option.get("type") == "Round trip"
    ):
        amount = _won(option.get("price"))
        if amount:
            return amount, f"귀국편 결과 왕복 요금 · 성인 {adults}명 · KRW"
    return None, "왕복 운임의 인원·통화·합계 단위 추가 확인 필요"


def _option_order(row: Json) -> int | float:
    amount = _won(row.get("price"))
    return amount if amount else math.inf


class Searches:
    def __init__(
        self,
        client: SerpClient,
        adults: int,
        *,
        outbound_limit: int = 3,
        hotel_detail_limit: int = 2,
        booking_limit: int = 1,
    ):
        self.client = client
        self.adults = adults
        self.outbound_limit = outbound_limit
        self.hotel_detail_limit = hotel_detail_limit
        self.booking_limit = booking_limit
        self._localization: Parameters = {
            "currency": "KRW",
            "gl": "kr",
            "hl": "en",
            "adults": adults,
        }

    def flights(
        self,
        candidate: Candidate,
        outbound_ok: Callable[[Leg], bool],
        roundtrip_ok: Callable[[Leg, Leg], bool],
    ) -> list[FlightQuote]:
        params: Parameters = {
            **self._localization,
            "engine": "google_flights",
            "departure_id": candidate.origin,
            "arrival_id": candidate.destination,
            "outbound_date": candidate.outbound.isoformat(),
            "return_date": candidate.return_date.isoformat(),
            "type": 1,
            "sort_by": 2,
        }
        response = self.client.search(params)
        link = _direct_flight_link(response, flight_link(candidate, self.adults))
        pending: list[tuple[FlightQuote, str | None]] = []
        seen: set[str] = set()
        for row in sorted(_flight_options(response), key=_option_order):
            token = row.get("departure_token")
            outbound = _leg(row)
            if not isinstance(token, str) or not token or token in seen or outbound is None:
                continue
            if not outbound_ok(outbound) or outbound.departure <= self.client.clock():
                continue
            if len(seen) >= self.outbound_limit:
                break
            seen.add(token)
            returns = self.client.search(
                {**params, "departure_token": token}, departure=outbound.departure
            )
            for result in _flight_options(returns):
                returning = _leg(result)
                if returning is None or returning.departure <= outbound.arrival:
                    continue
                if not roundtrip_ok(outbound, returning):
                    continue
                price, evidence = _fare(returns, result, self.adults)
                transfers = (
                    outbound.requires_airport_transfer or returning.requires_airport_transfer
                )
                quote_data = FlightQuote(
                    outbound,
                    returning,
                    price,
                    evidence,
                    "위탁수하물 포함 여부 추가 확인 필요",
                    _direct_flight_link(returns, link),
                    mandatory_extra=None if transfers else 0,
                )
                booking_token = result.get("booking_token")
                pending.append(
                    (quote_data, booking_token if isinstance(booking_token, str) else None)
                )

        pending.sort(key=lambda item: item[0].price if item[0].price is not None else math.inf)
        quotes = []
        booking_count = 0
        for quote_data, token in pending:
            if quote_data.price is not None and token and booking_count < self.booking_limit:
                booking_count += 1
                try:
                    booking = self.client.search(
                        {**params, "booking_token": token}, departure=quote_data.outbound.departure
                    )
                    quote_data = _with_booking(quote_data, booking)
                except SerpLimit:
                    # A calendar budget stop applies to all subsequent searches.
                    raise
                except SerpError:
                    quote_data = replace(
                        quote_data, baggage="예약 옵션 조회 실패 · 위탁수하물 추가 확인 필요"
                    )
            quotes.append(quote_data)
        return quotes

    def hotels(
        self, query: str, checkin: date, checkout: date, *, departure: datetime | None = None
    ) -> HotelQuote | None:
        if checkout <= checkin:
            return None

        params: Parameters = {
            **self._localization,
            "engine": "google_hotels",
            "q": query,
            "check_in_date": checkin.isoformat(),
            "check_out_date": checkout.isoformat(),
            "sort_by": 3,
        }
        response = self.client.search(params, departure=departure)
        if not _hotel_stay_matches(response, params):
            return None

        quotes = []
        details_count = 0
        seen = set()
        properties = _rows(response.get("properties"))
        search_info = _mapping(response.get("search_information"))
        if search_info.get("hotels_results_state") == "Showing results for property details":
            properties.append(response)
        for hotel in properties:
            name = hotel.get("name")
            if not isinstance(name, str) or not name:
                continue
            amount = _hotel_price(hotel, self.adults)
            token = hotel.get("property_token")
            if (
                amount is None
                and isinstance(token, str)
                and token
                and token not in seen
                and details_count < self.hotel_detail_limit
            ):
                details_count += 1
                seen.add(token)
                details = self.client.search(
                    {**params, "property_token": token}, departure=departure
                )
                if _hotel_stay_matches(details, params):
                    amount = _hotel_price(details, self.adults)
            if amount is not None:
                link = _google_search(
                    f"{name} {query} 호텔 {checkin} {checkout} 성인 {self.adults}명"
                )
                quotes.append(HotelQuote(name, amount, link))
        return min(quotes, key=lambda hotel: hotel.price, default=None)


def _with_booking(quote_data: FlightQuote, booking: Json) -> FlightQuote:
    linked_options = [
        _mapping(option.get("together")) for option in _rows(booking.get("booking_options"))
    ]
    matching_options = [
        option for option in linked_options if _won(option.get("price")) == quote_data.price
    ]
    if not matching_options:
        return quote_data
    # Use the baggage terms of an option with the same reported fare.
    option = next(
        (
            option
            for option in matching_options
            if _mapping(option.get("booking_request")).get("url")
        ),
        matching_options[0],
    )
    checked = [
        term for term in _strings(option.get("baggage_prices")) if "checked bag" in term.casefold()
    ]
    included = None
    charged = re.compile(r"\b(?:no (?:free )?checked bags?|checked bags?:\s*[^0\s])", re.IGNORECASE)
    free = re.compile(
        r"\b(?:[1-9]\d*\s+free checked bags?|checked bags?:\s*(?:free|0)\s*$)", re.IGNORECASE
    )
    if any(free.search(term) for term in checked):
        included = True
    elif any(charged.search(term) for term in checked):
        included = False

    baggage = ", ".join(checked) if checked else quote_data.baggage
    mandatory_extra = quote_data.mandatory_extra
    # The fee does not identify whether it applies per person or booking.
    if (
        not _mapping(option.get("booking_request")).get("url")
        and option.get("booking_phone")
        and _won(option.get("estimated_phone_service_fee")) != 0
    ):
        mandatory_extra = None
    return replace(
        quote_data,
        baggage=baggage,
        checked_bag_included=included,
        baggage_fee=0 if included else None,
        mandatory_extra=mandatory_extra,
    )


def _hotel_stay_matches(response: Json, params: Parameters) -> bool:
    reported = _mapping(response.get("search_parameters"))
    keys = ("adults", "currency", "check_in_date", "check_out_date")
    return all(_matches(reported.get(key), params[key]) for key in keys)


def _hotel_rates(hotel: Json) -> Iterable[Json]:
    yield hotel
    for offers in ("featured_prices", "prices"):
        for offer in _rows(hotel.get(offers)):
            yield offer
            for room in _rows(offer.get("rooms")):
                yield room
                yield from _rows(room.get("rates"))


def _hotel_price(hotel: Json, adults: int) -> int | None:
    amounts = []
    for rate in _hotel_rates(hotel):
        guests = rate.get("num_guests")
        if isinstance(guests, str) and guests.isascii() and guests.isdecimal() and len(guests) < 4:
            guests = int(guests)
        if type(guests) is not int or guests < adults:
            continue
        total = _mapping(rate.get("total_rate"))
        amount = _won(total.get("extracted_after_taxes_fees"))
        display = total.get("after_taxes_fees")
        if isinstance(display, str) and not re.search(r"KRW|₩|원", display, re.IGNORECASE):
            continue
        if amount:
            amounts.append(amount)
    return min(amounts, default=None)
