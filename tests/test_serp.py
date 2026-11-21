from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from trip_deal_watcher.model import KST
from trip_deal_watcher.serp import Searches, SerpClient, SerpError, SerpLimit
from trip_deal_watcher.state import Candidate, State

NOW = datetime(2026, 12, 1, 8, tzinfo=KST)
CANDIDATE = Candidate("ICN", "BKK", date(2026, 12, 4), date(2026, 12, 7))


def airport(code: str, when: str) -> dict:
    return {"id": code, "time": when}


def flight(origin, destination, departure, arrival, **details) -> dict:
    return {
        "flights": [
            {
                "departure_airport": airport(origin, departure),
                "arrival_airport": airport(destination, arrival),
                "flight_number": "EX 501",
            }
        ],
        "type": "Round trip",
        **details,
    }


def client(state, transport, *, clock=lambda: NOW, authorize=lambda: None, cap=10):
    return SerpClient(
        state,
        api_key="fake-test-key",
        monthly_limit=cap,
        cache_ttl=timedelta(hours=1),
        authorize=authorize,
        clock=clock,
        transport=transport,
    )


class SerpTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_round_trip_price_read_once_after_return_selection(self):
        for adults, expected in [(3, 1080000), (None, None)]:
            with self.subTest(adults=adults):
                self._round_trip_price_case(adults, expected)

    def _round_trip_price_case(self, adults, expected):
        calls = []

        def transport(params):
            calls.append(params)
            if "departure_token" not in params:
                return {
                    "best_flights": [
                        flight(
                            "ICN",
                            "BKK",
                            "2026-12-04 10:00",
                            "2026-12-04 14:00",
                            price=950000,
                            departure_token="outbound-token",
                        )
                    ],
                }
            return {
                "search_parameters": {**params, "adults": adults},
                "best_flights": [
                    flight("BKK", "ICN", "2026-12-07 23:15", "2026-12-08 06:30", price=1080000)
                ],
            }

        with State(self.root / f"flight-{adults}.sqlite3") as state:
            searches = Searches(client(state, transport), 3)
            result = searches.flights(CANDIDATE, lambda _: True, lambda _, __: True)
            assert state.api_usage("2026-12") == 2

        assert len(calls) == 2
        assert all(
            call["type"] == 1 and call["adults"] == 3 and call["currency"] == "KRW"
            for call in calls
        )
        assert calls[1]["departure_token"] == "outbound-token"
        assert len(result) == 1
        assert result[0].price == expected
        assert result[0].returning.arrival.date() == date(2026, 12, 8)
        assert result[0].returning.arrival.utcoffset() == timedelta(hours=9)

    def test_discard_invalid_outbound_before_followup(self):
        calls = []

        def transport(params):
            calls.append(params)
            return {
                "other_flights": [
                    flight(
                        "ICN",
                        "BKK",
                        "2026-12-04 10:00",
                        "2026-12-04 14:00",
                        price=950000,
                        departure_token="outbound-token",
                    )
                ]
            }

        with State(self.root / "state.sqlite3") as state:
            result = Searches(client(state, transport), 3).flights(
                CANDIDATE, lambda _: False, lambda _, __: True
            )

        assert result == []
        assert len(calls) == 1

    def test_hotel_requires_tax_inclusive_stay_total_and_capacity_on_one_offer(self):
        calls = []

        def transport(params):
            calls.append(params)
            if "property_token" in params:
                return {
                    "search_parameters": params,
                    "featured_prices": [
                        {
                            "rooms": [
                                {
                                    "num_guests": 3,
                                    "total_rate": {"extracted_after_taxes_fees": 490000},
                                    "rates": [
                                        {
                                            "num_guests": 2,
                                            "total_rate": {"extracted_after_taxes_fees": 210000},
                                        },
                                        {
                                            "num_guests": "3",
                                            "total_rate": {"extracted_after_taxes_fees": 460000},
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                }
            return {
                "search_parameters": params,
                "properties": [
                    {
                        "name": "Nightly Only",
                        "num_guests": 3,
                        "rate_per_night": {"extracted_after_taxes_fees": 90000},
                        "total_rate": {"extracted_display_price": 240000},
                    },
                    {
                        "name": "Unknown Capacity",
                        "total_rate": {"extracted_after_taxes_fees": 330000},
                    },
                    {"name": "Confirmed Hotel", "property_token": "property-token"},
                ],
            }

        with State(self.root / "state.sqlite3") as state:
            searches = Searches(client(state, transport), 3)
            quote = searches.hotels("Bangkok", date(2026, 12, 4), date(2026, 12, 7))

        assert quote is not None
        assert quote.name == "Confirmed Hotel"
        assert quote.price == 460000
        assert len(calls) == 2
        assert calls[1]["property_token"] == "property-token"
        assert all(call["adults"] == 3 for call in calls)
        assert all(call["check_out_date"] == "2026-12-07" for call in calls)

    def test_same_day_search_only_checks_return_of_future_outbound(self):
        calls = []
        same_day = datetime(2026, 12, 4, 12, tzinfo=KST)

        def transport(params):
            calls.append(params)
            if "departure_token" in params:
                return {
                    "search_parameters": params,
                    "best_flights": [
                        flight("BKK", "ICN", "2026-12-07 23:15", "2026-12-08 06:30", price=1100000)
                    ],
                }
            return {
                "best_flights": [
                    flight(
                        "ICN",
                        "BKK",
                        "2026-12-04 10:00",
                        "2026-12-04 14:00",
                        price=900000,
                        departure_token="past",
                    ),
                    flight(
                        "ICN",
                        "BKK",
                        "2026-12-04 13:00",
                        "2026-12-04 17:00",
                        price=1100000,
                        departure_token="future",
                    ),
                ]
            }

        with State(self.root / "state.sqlite3") as state:
            searches = Searches(client(state, transport, clock=lambda: same_day), 3)
            quotes = searches.flights(CANDIDATE, lambda _: True, lambda _, __: True)

        assert len(calls) == 2
        assert calls[1]["departure_token"] == "future"
        assert len(quotes) == 1
        assert quotes[0].outbound.departure.hour == 13

    def test_specific_hotel_can_return_detail_on_first_request(self):
        calls = []

        def transport(params):
            calls.append(params)
            return {
                "search_parameters": params,
                "search_information": {
                    "hotels_results_state": "Showing results for property details"
                },
                "name": "Exact Hotel",
                "prices": [
                    {
                        "num_guests": 3,
                        "total_rate": {"extracted_after_taxes_fees": 455000},
                    }
                ],
            }

        with State(self.root / "state.sqlite3") as state:
            quote = Searches(client(state, transport), 3).hotels(
                "Exact Hotel", date(2026, 12, 4), date(2026, 12, 7)
            )

        assert quote is not None
        assert quote.price == 455000
        assert len(calls) == 1

    def test_cache_upserts_and_cap_survive_reopening_state(self):
        path = self.root / "state.sqlite3"
        calls = []

        def transport(params):
            calls.append(params)
            return {
                "search_metadata": {
                    "status": "Success",
                    "url": "https://example.com?api_key=fake-test-key",
                },
                "search_parameters": {**params, "api_key": "fake-test-key"},
            }

        params = {"engine": "google_flights", "departure_token": "outbound-token"}
        with State(path) as state:
            result = client(state, transport, cap=1).search(params)

        with State(path) as state:
            search = client(state, transport, cap=1)
            assert search.search(params) == result
            assert state.api_usage("2026-12") == 1
            with self.assertRaises(SerpLimit):
                search.search({"engine": "google_hotels"})

        assert len(calls) == 1
        assert "fake-test-key" not in str(result)

    def test_cutoff_blocks_cache_and_all_remote_followups(self):
        cutoff = datetime(2026, 12, 8, 20, tzinfo=KST)
        current = [cutoff]
        calls = []

        def authorize():
            if current[0] > cutoff:
                raise SerpError("호출 종료")

        def transport(params):
            calls.append(params)
            current[0] += timedelta(seconds=1)
            return {"search_metadata": {"status": "Success"}}

        with State(self.root / "state.sqlite3") as state:
            search = client(state, transport, clock=lambda: current[0], authorize=authorize)
            params = {"engine": "google_flights"}
            search.search(params)
            with self.assertRaises(SerpError):
                search.search(params)
            with self.assertRaises(SerpError):
                search.search({**params, "departure_token": "outbound-token"})
            assert state.api_usage("2026-12") == 1

        assert len(calls) == 1
