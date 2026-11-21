from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from .model import KST, TripConfig
from .serp import Searches, SerpClient
from .state import Candidate, State
from .workflow import evaluate, to_notify


def _leg(origin, destination, departure, arrival):
    return {
        "flights": [
            {
                "departure_airport": {"id": origin, "time": departure},
                "arrival_airport": {"id": destination, "time": arrival},
            }
        ],
        "price": 1200000,
        "type": "Round trip",
    }


def sample_response(params):
    engine = params["engine"]
    envelope = {"search_parameters": params, "search_metadata": {"status": "Success"}}
    if engine == "google_hotels" and "property_token" in params:
        return {
            **envelope,
            "featured_prices": [
                {
                    "rooms": [
                        {
                            "rates": [
                                {
                                    "num_guests": 3,
                                    "rate_per_night": {"extracted_after_taxes_fees": 200000},
                                    "total_rate": {"extracted_after_taxes_fees": 600000},
                                }
                            ]
                        }
                    ],
                }
            ],
        }
    if engine == "google_hotels":
        return {
            **envelope,
            "properties": [
                {
                    "name": "샘플 다낭 숙소",
                    "property_token": "sample-hotel",
                    "rate_per_night": {"extracted_after_taxes_fees": 200000},
                }
            ],
        }
    if "booking_token" in params:
        return {
            **envelope,
            "booking_options": [
                {"together": {"price": 1200000, "baggage_prices": ["1 free checked bag"]}}
            ],
        }
    if "departure_token" in params:
        return {
            **envelope,
            "best_flights": [
                {
                    **_leg("DAD", "ICN", "2026-12-06 23:00", "2026-12-07 06:30"),
                    "booking_token": "sample-booking",
                }
            ],
        }
    return {
        **envelope,
        "best_flights": [
            {
                **_leg("ICN", "DAD", "2026-12-03 10:00", "2026-12-03 13:00"),
                "departure_token": "sample-outbound",
            }
        ],
    }


def run_sample(config: TripConfig) -> int:
    candidate = Candidate("ICN", "DAD", date(2026, 12, 3), date(2026, 12, 6))
    fixed = datetime(2026, 12, 2, 8, tzinfo=KST)

    def clock():
        return fixed

    print("샘플 데이터 · 외부 조회 및 Telegram 전송 없음")
    with (
        TemporaryDirectory(prefix="trip-sample-") as path,
        State(Path(path) / "sample.sqlite3") as state,
    ):
        state.add_candidate(candidate)
        searches = Searches(
            SerpClient(
                state,
                api_key="sample-unusable-key",
                monthly_limit=config.monthly_limit,
                cache_ttl=timedelta(minutes=config.cache_minutes),
                authorize=lambda: None,
                clock=clock,
                transport=sample_response,
            ),
            config.adults,
            hotel_detail_limit=config.hotel_detail_limit,
            outbound_limit=config.outbound_limit,
            booking_limit=config.booking_limit,
        )
        queued = state.pending_candidates()[0]
        result = evaluate(config, searches, queued.candidate, clock)
        state.record_result(candidate, result.record(), fixed, queued.version)
        notifications = to_notify(
            config, [result], lambda item: state.last_notification(item, "console"), True
        )
        print(result.text())
        if notifications and result.total is not None:
            state.record_notification(result.notification_key(), "console", result.total, fixed)
        print(f"샘플 응답 {state.api_usage('2026-12')}건 · 예산 알림 {len(notifications)}건")
    return 0
