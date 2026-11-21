from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from trip_deal_watcher import __main__ as cli
from trip_deal_watcher.model import KST, load_config
from trip_deal_watcher.sample import sample_response
from trip_deal_watcher.serp import Searches, SerpClient
from trip_deal_watcher.state import Candidate, State
from trip_deal_watcher.workflow import evaluate, to_notify

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "trip.yaml"
SAVED_CONFIG = load_config(CONFIG_PATH)
CONFIG = replace(
    SAVED_CONFIG,
    destinations={
        **SAVED_CONFIG.destinations,
        "DAD": replace(
            SAVED_CONFIG.destinations["DAD"],
            food=(18000, 32000),
            transport=(6000, 12000),
            airport_transfer=None,
        ),
    },
)
NOW = datetime(2026, 12, 2, 8, tzinfo=KST)
CANDIDATE = Candidate("ICN", "DAD", date(2026, 12, 3), date(2026, 12, 6))


class WorkflowTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "test.sqlite3"

    def evaluate(self, config=CONFIG, candidate=CANDIDATE, transport=sample_response):
        with State(self.db) as state:
            searches = Searches(
                SerpClient(
                    state,
                    api_key="local-test",
                    monthly_limit=30,
                    cache_ttl=timedelta(0),
                    authorize=lambda: None,
                    clock=lambda: NOW,
                    transport=transport,
                ),
                config.adults,
            )
            return evaluate(config, searches, candidate, lambda: NOW)

    def test_budget_inclusive_and_no_double_count(self):
        total = 2328000
        at_budget = self.evaluate(replace(CONFIG, budget=total))
        self.assertEqual(at_budget.status, "eligible")
        self.assertEqual(at_budget.flight.price, 1200000)
        self.assertEqual(at_budget.hotel.price, 600000)
        self.assertEqual(at_budget.total, total)
        self.assertIn("1인 평균 776,000원", at_budget.text())
        self.assertEqual(self.evaluate(replace(CONFIG, budget=total - 1)).status, "over_budget")

    def test_airport_transfer_is_charged_once_for_group(self):
        with_transfer = replace(
            CONFIG,
            destinations={
                **CONFIG.destinations,
                "DAD": replace(CONFIG.destinations["DAD"], airport_transfer=(7000, 15000)),
            },
        )
        result = self.evaluate(with_transfer)
        self.assertEqual(result.total, 2343000)
        self.assertIn("추정 공항 왕복 교통비 7,000원~15,000원", result.text())

    def test_saved_costs_command_uses_no_search_or_state(self):
        output = StringIO()
        with (
            patch.object(cli, "SerpClient") as api,
            patch.object(cli, "State") as state,
            redirect_stdout(output),
        ):
            self.assertEqual(
                cli.main(["--config", str(CONFIG_PATH), "costs", "ngo", "--days", "4"]), 0
            )
        self.assertIn("나고야 (NGO)", output.getvalue())
        self.assertIn("항공·숙박 외 현지 비용 상단", output.getvalue())
        api.assert_not_called()
        state.assert_not_called()

    def test_nightly_rate_alone_cannot_qualify(self):
        def transport(params):
            response = sample_response(params)
            if "property_token" in params:
                rate = response["featured_prices"][0]["rooms"][0]["rates"][0]
                rate.pop("total_rate")
            return response

        result = self.evaluate(transport=transport)
        self.assertEqual(result.status, "review")
        self.assertIsNone(result.total)

    def test_overnight_korean_return_counts_four_weekdays(self):
        candidate = replace(CANDIDATE, outbound=date(2026, 12, 2))
        observed = []

        def transport(params):
            observed.append(params["engine"])
            response = sample_response(params)
            if "departure_token" not in params:
                segment = response["best_flights"][0]["flights"][0]
                segment["departure_airport"]["time"] = "2026-12-02 22:00"
                segment["arrival_airport"]["time"] = "2026-12-03 01:00"
            return response

        self.assertIsNone(CONFIG.candidate_reason(candidate))
        self.assertEqual(
            self.evaluate(candidate=candidate, transport=transport).status, "unavailable"
        )
        self.assertEqual(observed, ["google_flights", "google_flights"])

    def test_same_korean_schedule_deduplicates_and_requires_fifty_thousand_drop(self):
        result = self.evaluate()
        key = result.notification_key()
        self.assertEqual(key.return_date, date(2026, 12, 7))
        alternate = replace(result, candidate=key, total=result.total + 10)
        self.assertEqual(to_notify(CONFIG, [alternate, result], lambda _: None, True), [result])
        self.assertEqual(to_notify(CONFIG, [result], lambda _: result.total + 49999, False), [])
        self.assertEqual(
            to_notify(CONFIG, [result], {key: result.total + 50000}.get, False), [result]
        )

    def test_telegram_retries_without_another_search(self):
        with State(self.db) as state:
            state.add_candidate(CANDIDATE)

        def client(state, **kwargs):
            return SerpClient(state, transport=sample_response, **kwargs)

        env = {
            "SERPAPI_API_KEY": "local-test",
            "TELEGRAM_ENABLED": "1",
            "TELEGRAM_BOT_TOKEN": "local-bot",
            "TELEGRAM_CHAT_ID": "local-chat",
        }
        args = ["--config", str(CONFIG_PATH), "--db", str(self.db), "check"]
        with (
            patch.object(cli, "now_kst", return_value=NOW),
            patch.object(cli, "_environment", return_value=env),
            patch.object(cli, "SerpClient", side_effect=client) as make_client,
            patch.object(cli, "send_telegram", side_effect=[False, True]) as send,
            redirect_stdout(StringIO()),
            redirect_stderr(StringIO()),
        ):
            self.assertEqual(cli.main(args), 1)
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(make_client.call_count, 1)
            self.assertEqual(send.call_count, 2)
        with State(self.db) as state:
            self.assertEqual(state.api_usage("2026-12"), 5)
            self.assertFalse(state.pending_candidates())
            self.assertFalse(state.pending_telegram())
            key = replace(CANDIDATE, return_date=date(2026, 12, 7))
            saved = SAVED_CONFIG.destinations["DAD"]
            food, transport = saved.group_daily_costs(3, 4)
            transfer = saved.airport_transfer[1] if saved.airport_transfer else 0
            expected = 1800000 + food[1] + transport[1] + transfer + (saved.other_required or 0)
            self.assertEqual(state.last_notification(key, "telegram"), expected)

    def test_delayed_final_check_creates_no_client(self):
        self.assertTrue(CONFIG.in_scheduled_window(CONFIG.cutoff + timedelta(seconds=20)))
        just_late = CONFIG.stop_at
        self.assertFalse(CONFIG.in_scheduled_window(just_late))
        args = ["--config", str(CONFIG_PATH), "--db", str(self.db), "check", "--scheduled"]
        with (
            patch.object(cli, "now_kst", return_value=just_late),
            patch.object(cli, "SerpClient") as client,
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(cli.main(args), 0)
        client.assert_not_called()
