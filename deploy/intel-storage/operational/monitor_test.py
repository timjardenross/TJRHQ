"""Tests for monitor.py. Every dependency is a fake: docker and psql, systemctl, the router's HTTP, the hosted database and the
server's resources. Nothing here reaches a real store, router, unit or hosted service. Synthetic values only.
Run: python3 -B -m pytest -p no:cacheprovider monitor_test.py   (or python3 -B monitor_test.py)
"""

import argparse
import asyncio
import json
import os
import socket
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_guard
import monitor as m

NOW = 1_800_000_000.0
SECRET_TEXT = "unit-test-signing-secret-not-used-anywhere-else-0123456789"


class FakeHost:
    """Stands in for docker and systemctl. Answers with the first canned answer whose key occurs in the joined command."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, argv):
        line = " ".join(argv)
        self.calls.append(line)
        for key, value in self.answers.items():
            if key in line:
                return value
        return (1, "")

    def asked(self, key):
        return any(key in c for c in self.calls)


def healthy_store(**over):
    """Canned answers for a store that is up, checksummed, healthy, fresh and synchronised (pre_cutover shape)."""
    answers = {
        "select 1": (0, "1\n"),
        "data_checksums": (
            0,
            json.dumps({"checksums": "on", "checksum_failures": 0}) + "\n",
        ),
        "inspect -f": (0, "healthy\n"),
        "intel_sync.run": (
            0,
            json.dumps({"finished_epoch": NOW - 600, "errors": []}) + "\n",
        ),
        "intelligence_events": (
            0,
            json.dumps({"events_epoch": NOW - 600, "notes_epoch": NOW - 3600}) + "\n",
        ),
        "is-enabled tjrhq-intel-ops-sync.timer": (0, "enabled\n"),
        "is-active tjrhq-intel-ops-sync.timer": (0, "active\n"),
        "is-active tjrhq-intel-ops-sync.service": (3, "inactive\n"),
    }
    answers.update(over)
    return answers


def args(directory, socket_path, mode="pre_cutover", **over):
    ns = argparse.Namespace(
        mode=mode,
        target_socket=socket_path,
        dir=directory,
        max_sync_age_min=330,
        max_event_write_age_min=240,
        max_note_write_age_h=72,
        max_backup_age_h=30,
        router_secret="/unused",
        read_only=True,
    )
    for key, value in over.items():
        setattr(ns, key, value)
    return ns


def no_server(run):
    return {}, []


def hosted_ok(mb=120.0):
    async def fetch():
        return mb

    return fetch


class Env(unittest.TestCase):
    """A temporary data directory and a real unix socket file, so the socket test does not need a store."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = Path(self.tmp)
        self.sock_dir = (
            self.tmp
        )  # --target-socket is the socket directory; the server socket is inside it
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(os.path.join(self.sock_dir, m.PG_SOCKET_FILE))

    def tearDown(self):
        self.listener.close()
        for entry in self.dir.iterdir():
            entry.unlink()
        self.dir.rmdir()

    def write_backup(self, age_h=1.0, body=None):
        state = self.dir / m.BACKUP_STATE
        state.write_text(
            body
            if body is not None
            else json.dumps(
                {"snapshot": "abc12345", "time": "x", "source_watermark": "y"}
            )
        )
        os.utime(state, (NOW - age_h * 3600, NOW - age_h * 3600))


class Store(Env):
    def test_reachable_when_socket_and_select_answer(self):
        facts, problems, ok = m.check_store(FakeHost(healthy_store()), self.sock_dir)
        self.assertEqual((problems, ok, facts["store_reachable"]), ([], True, True))

    def test_socket_missing_is_a_loud_problem(self):
        _, problems, ok = m.check_store(FakeHost({}), os.path.join(self.tmp, "absent"))
        self.assertFalse(ok)
        self.assertEqual(m.alert_key(problems[0]), "local store unavailable")

    def test_select_failure_is_a_problem(self):
        _, problems, ok = m.check_store(FakeHost({"select 1": (2, "")}), self.sock_dir)
        self.assertFalse(ok)
        self.assertTrue(
            problems[0].startswith("local store unavailable: SELECT 1 failed")
        )

    def test_select_wrong_answer_is_a_problem(self):
        _, problems, ok = m.check_store(
            FakeHost({"select 1": (0, "2\n")}), self.sock_dir
        )
        self.assertFalse(ok)
        self.assertIn("unexpected answer", problems[0])

    def test_query_is_read_only_and_as_root_through_docker_exec(self):
        host = FakeHost({"select 1": (0, "1\n")})
        m.check_store(host, self.sock_dir)
        self.assertEqual(
            host.calls,
            [
                "docker exec -u root tjrhq-intel-ops psql -U postgres -d intel -X -q -At -c select 1"
            ],
        )


class Integrity(unittest.TestCase):
    def test_on_and_clean_is_ok(self):
        facts, problems = m.check_integrity(FakeHost(healthy_store()))
        self.assertEqual(problems, [])
        self.assertEqual(facts["checksums"], "on")

    def test_checksums_off(self):
        host = FakeHost(
            healthy_store(
                data_checksums=(
                    0,
                    json.dumps({"checksums": "off", "checksum_failures": 0}),
                )
            )
        )
        self.assertEqual(
            m.check_integrity(host)[1], ["local store data checksums are not on"]
        )

    def test_checksum_failures_recorded(self):
        host = FakeHost(
            healthy_store(
                data_checksums=(
                    0,
                    json.dumps({"checksums": "on", "checksum_failures": 3}),
                )
            )
        )
        self.assertEqual(
            m.check_integrity(host)[1], ["local store checksum failures recorded: 3"]
        )

    def test_unhealthy_container(self):
        host = FakeHost(healthy_store(**{"inspect -f": (0, "unhealthy\n")}))
        self.assertEqual(
            m.check_integrity(host)[1], ["local store container not healthy: unhealthy"]
        )


class Writes(unittest.TestCase):
    def events(self, events, notes):
        return FakeHost(
            {
                "intelligence_events": (
                    0,
                    json.dumps({"events_epoch": events, "notes_epoch": notes}),
                )
            }
        )

    def test_fresh_writes_are_ok(self):
        facts, problems = m.check_writes(
            self.events(NOW - 60, NOW - 3600), NOW, 240, 72
        )
        self.assertEqual((problems, facts["events_write_age_min"]), ([], 1))

    def test_stale_events_alert_with_stable_key(self):
        _, problems = m.check_writes(self.events(NOW - 300 * 60, None), NOW, 240, 72)
        self.assertEqual(
            problems, ["local intelligence writes stale: events 300 min old, limit 240"]
        )
        self.assertEqual(m.alert_key(problems[0]), "local intelligence writes stale")

    def test_stale_notes_alert_on_their_own_limit(self):
        _, problems = m.check_writes(
            self.events(NOW - 60, NOW - 100 * 3600), NOW, 240, 72
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("notes", problems[0])

    def test_no_events_is_a_problem(self):
        self.assertEqual(
            m.check_writes(self.events(None, None), NOW, 240, 72)[1],
            ["local intelligence_events has no writes"],
        )

    def test_idle_notes_table_alone_is_not_a_problem(self):
        self.assertEqual(
            m.check_writes(self.events(NOW - 60, None), NOW, 240, 72)[1], []
        )


class Router(Env):
    def run_probe(self, statuses, secret_text=SECRET_TEXT):
        secret = os.path.join(self.tmp, "jwt-secret")
        Path(secret).write_text(secret_text + "\n")
        seen = []

        def http_get(path, token):
            seen.append((path, token))
            return statuses[(path, token is not None)]

        facts, problems = m.check_router(secret, http_get)
        return facts, problems, seen

    def statuses(self, local=200, anonymous=401, unlisted=404):
        return {
            (m.ROUTER_LOCAL_PROBE, True): local,
            (m.ROUTER_LOCAL_PROBE, False): anonymous,
            (m.ROUTER_UNLISTED_PROBE, True): unlisted,
        }

    def test_expected_answers_are_ok(self):
        facts, problems, _ = self.run_probe(self.statuses())
        self.assertEqual(problems, [])
        self.assertEqual(facts["router_local_status"], 200)

    def test_probe_token_is_a_valid_local_read_token_and_is_not_reported(self):
        facts, problems, seen = self.run_probe(self.statuses())
        token = seen[0][1]
        self.assertEqual(
            local_guard.verify_local_token(token, SECRET_TEXT.encode()), "intel_read"
        )
        self.assertNotIn(token, json.dumps(facts) + json.dumps(problems))

    def test_local_name_refused_is_a_problem(self):
        _, problems, _ = self.run_probe(self.statuses(local=401))
        self.assertEqual(problems, ["router local-name probe failed: status 401"])

    def test_local_name_served_without_token_is_a_problem(self):
        _, problems, _ = self.run_probe(self.statuses(anonymous=200))
        self.assertEqual(
            m.alert_key(problems[0]), "router local-name probe without a token failed"
        )

    def test_unlisted_name_not_404_is_a_problem(self):
        _, problems, _ = self.run_probe(self.statuses(unlisted=200))
        self.assertEqual(problems, ["router unlisted-name probe failed: status 200"])

    def test_unreachable_router_is_a_problem(self):
        _, problems, _ = self.run_probe({key: 0 for key in self.statuses()})
        self.assertEqual(len(problems), 3)

    def test_unreadable_secret_is_a_problem(self):
        _facts, problems = m.check_router(
            os.path.join(self.tmp, "missing"), lambda p, t: 0
        )
        self.assertEqual(
            problems, ["router probe could not read the local token secret"]
        )


class Backup(Env):
    def test_fresh_backup_is_ok(self):
        self.write_backup(age_h=2)
        facts, problems = m.check_backup(self.dir, NOW, 30)
        self.assertEqual(problems, [])
        self.assertEqual(facts["backup_age_h"], 2.0)

    def test_stale_backup_alerts(self):
        self.write_backup(age_h=31)
        problems = m.check_backup(self.dir, NOW, 30)[1]
        self.assertEqual(m.alert_key(problems[0]), "local store backup stale")

    def test_never_succeeded(self):
        self.assertEqual(
            m.check_backup(self.dir, NOW, 30)[1], ["local store backup never succeeded"]
        )

    def test_state_without_snapshot_is_unreadable(self):
        self.write_backup(body=json.dumps({"time": "x"}))
        self.assertEqual(
            m.check_backup(self.dir, NOW, 30)[1],
            ["local store backup state unreadable: no snapshot"],
        )

    def test_state_not_json_is_unreadable(self):
        self.write_backup(body="not json")
        self.assertEqual(
            m.check_backup(self.dir, NOW, 30)[1],
            ["local store backup state unreadable"],
        )


class SyncPreCutover(Env):
    def test_recent_clean_run_is_ok(self):
        facts, problems = m.check_sync_status(FakeHost(healthy_store()), NOW, 330)
        self.assertEqual((problems, facts["last_sync_age_min"]), ([], 10))

    def test_stale_run_alerts_with_stable_key(self):
        host = FakeHost(
            healthy_store(
                **{
                    "intel_sync.run": (
                        0,
                        json.dumps({"finished_epoch": NOW - 400 * 60, "errors": []}),
                    )
                }
            )
        )
        problems = m.check_sync_status(host, NOW, 330)[1]
        self.assertEqual(m.alert_key(problems[0]), "last synchronisation stale")

    def test_errors_alert(self):
        host = FakeHost(
            healthy_store(
                **{
                    "intel_sync.run": (
                        0,
                        json.dumps({"finished_epoch": NOW, "errors": ["x"]}),
                    )
                }
            )
        )
        self.assertEqual(
            m.check_sync_status(host, NOW, 330)[1],
            ["the last synchronisation reported errors"],
        )

    def test_no_run_alerts(self):
        self.assertEqual(
            m.check_sync_status(FakeHost({"intel_sync.run": (0, "")}), NOW, 330)[1],
            ["no synchronisation has completed"],
        )

    def test_egress_over_limit_alerts(self):
        runs = self.dir / "sync.jsonl"
        started = datetime.fromtimestamp(NOW - 3600, UTC).isoformat()
        runs.write_text(json.dumps({"started": started, "bytes": 61 * 1048576}) + "\n")
        facts, problems = m.check_sync_payload(runs, NOW)
        self.assertEqual(facts["sync_payload_mb_24h"], 61.0)
        self.assertEqual(
            m.alert_key(problems[0]),
            "synchronisation carried more than 60 MB in 24 hours",
        )


class SyncDisabled(unittest.TestCase):
    def test_disabled_and_inactive_is_ok(self):
        host = FakeHost(
            {
                "is-enabled": (1, "disabled\n"),
                "is-active tjrhq-intel-ops-sync.timer": (3, "inactive\n"),
                "is-active tjrhq-intel-ops-sync.service": (3, "inactive\n"),
            }
        )
        self.assertEqual(m.check_sync_disabled(host)[1], [])

    def test_enabled_timer_alerts(self):
        host = FakeHost(
            {
                "is-enabled tjrhq-intel-ops-sync.timer": (0, "enabled\n"),
                "is-active tjrhq-intel-ops-sync.timer": (3, "inactive\n"),
            }
        )
        self.assertEqual(
            m.check_sync_disabled(host)[1],
            ["hosted-to-local sync still enabled or running after cutover"],
        )

    def test_running_service_alerts(self):
        host = FakeHost(
            {
                "is-enabled tjrhq-intel-ops-sync.timer": (1, "disabled\n"),
                "is-active tjrhq-intel-ops-sync.timer": (3, "inactive\n"),
                "is-active tjrhq-intel-ops-sync.service": (0, "activating\n"),
            }
        )
        self.assertEqual(len(m.check_sync_disabled(host)[1]), 1)


class Collect(Env):
    def run_collect(self, mode, answers, hosted=None, http_get=None, **over):
        host = FakeHost(answers)
        probes = []

        def default_router(path, token):
            if path == m.ROUTER_UNLISTED_PROBE:
                return 404
            return 200 if token else 401

        def http(path, token):
            probes.append(path)
            return (http_get or default_router)(path, token)

        ns = args(
            str(self.dir),
            self.sock_dir,
            mode=mode,
            router_secret=self.router_secret(),
            **over,
        )
        facts, problems = asyncio.run(
            m.collect(
                ns,
                run=host,
                hosted=hosted or hosted_ok(),
                http_get=http,
                server=no_server,
                now=NOW,
            )
        )
        return facts, problems, host, probes

    def router_secret(self):
        path = os.path.join(self.tmp, "jwt-secret")
        Path(path).write_text(SECRET_TEXT + "\n")
        return path

    def test_pre_cutover_runs_sync_checks_not_post_checks(self):
        self.write_backup()
        facts, problems, host, probes = self.run_collect("pre_cutover", healthy_store())
        self.assertEqual(problems, [])
        self.assertTrue(host.asked("intel_sync.run"))
        self.assertFalse(host.asked("intelligence_events"))
        self.assertEqual(probes, [])
        self.assertEqual(facts["mode"], "pre_cutover")

    def test_post_cutover_runs_local_authority_checks_not_sync(self):
        self.write_backup()
        answers = healthy_store(
            **{
                "is-enabled tjrhq-intel-ops-sync.timer": (1, "disabled\n"),
                "is-active tjrhq-intel-ops-sync.timer": (3, "inactive\n"),
            }
        )
        facts, problems, host, probes = self.run_collect("post_cutover", answers)
        self.assertEqual(problems, [])
        self.assertFalse(host.asked("intel_sync.run"))
        self.assertTrue(host.asked("intelligence_events"))
        self.assertEqual(
            probes,
            [m.ROUTER_LOCAL_PROBE, m.ROUTER_LOCAL_PROBE, m.ROUTER_UNLISTED_PROBE],
        )
        self.assertEqual(facts["router_unlisted_status"], 404)

    def test_post_cutover_with_store_down_skips_store_queries_and_reports_once(self):
        self.write_backup()
        _, problems, host, _ = self.run_collect("post_cutover", {"select 1": (2, "")})
        self.assertFalse(host.asked("intelligence_events"))
        self.assertEqual(
            sum(m.alert_key(p) == "local store unavailable" for p in problems), 1
        )

    def test_query_failure_mid_run_becomes_a_named_problem(self):
        self.write_backup()
        answers = healthy_store(**{"intel_sync.run": (2, "")})
        _, problems, _, _ = self.run_collect("pre_cutover", answers)
        self.assertIn("local store query failed: psql exit 2", problems)

    def test_hosted_capacity_levels_still_alert(self):
        self.write_backup()
        _, problems, _, _ = self.run_collect(
            "pre_cutover", healthy_store(), hosted=hosted_ok(455.2)
        )
        self.assertEqual(
            problems,
            ["hosted database at or above 450 MB: stop unnecessary new growth"],
        )

    def test_hosted_unreadable_alerts(self):
        self.write_backup()

        async def broken():
            raise OSError("refused")

        _, problems, _, _ = self.run_collect(
            "pre_cutover", healthy_store(), hosted=broken
        )
        self.assertEqual(problems, ["hosted size not read: OSError"])

    def test_unknown_mode_is_refused_by_the_parser(self):
        with self.assertRaises(SystemExit):
            m.main(["--mode", "maybe", "--read-only", "--dir", self.tmp])


class AlertOnce(unittest.TestCase):
    def test_a_problem_alerts_once_per_day_and_a_changing_number_does_not_re_alert(
        self,
    ):
        today = "2026-12-06"
        first = ["local intelligence writes stale: events 300 min old, limit 240"]
        self.assertEqual(m.fresh_problems(first, {}, today), first)
        later = ["local intelligence writes stale: events 330 min old, limit 240"]
        self.assertEqual(
            m.fresh_problems(later, {"local intelligence writes stale": today}, today),
            [],
        )

    def test_a_new_day_alerts_again(self):
        problems = ["local store backup stale: last success 40 h ago, limit 30 h"]
        self.assertEqual(
            m.fresh_problems(
                problems, {"local store backup stale": "2026-12-05"}, "2026-12-06"
            ),
            problems,
        )


if __name__ == "__main__":
    unittest.main()
