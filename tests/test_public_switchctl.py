"""The public parallax-switch (parallax_emu/switchctl.py): the same wire contract as the private helper (frozen step-1
fixtures), a smaller set of switches (what `parallax-emu switch` can change), plain reasons for the rest."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from parallax_emu import switchctl

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "dais_step1")
NODES = switchctl.registry()
TABLE = {r["id"]: r for r in switchctl.dispatch_table(NODES)}
PUBLIC_BUTTONS = {"throne", "parcels", "parcels.bank", "boats.sailing", "banners.place", "qol.hott", "qol.guildbank",
                  "qol.personaltribute", "extras.gd_pom_castle", "mercs_a.system", "mercs_a.hiring_pok",
                  "mercs_a.autonomy", "mercs_a.cleric", "mercs_a.enchanter", "mercs_a.shaman", "mercs_a.rogue",
                  "mercs_a.auto_roles"}


def fixture(name):
    with open(os.path.join(FIXTURES, name)) as handle:
        return json.load(handle)


class Table(unittest.TestCase):
    def test_the_buttons_are_the_switches_the_public_cli_can_change(self):
        self.assertEqual({i for i, r in TABLE.items() if r["status"] == "button"}, PUBLIC_BUTTONS)

    def test_the_rest_say_why(self):
        for node_id, row in TABLE.items():
            if row["status"] == "none":
                self.assertTrue(row["reason"], node_id)
        self.assertEqual(TABLE["extras.hotzones"]["status"], "own-page")
        self.assertEqual(TABLE["ldon.agents"]["status"], "part")
        self.assertEqual(TABLE["banners"]["status"], "part")
        self.assertEqual(TABLE["events.halloween"]["status"], "own-page")
        self.assertNotIn("events.brewday", TABLE)
        self.assertEqual(TABLE["mercs_a"]["status"], "none")             # a step row: no Dais button

    def test_every_button_agrees_with_the_frozen_private_table(self):
        frozen = {r["id"]: r for r in fixture("dispatch_table.json")}
        for node_id in PUBLIC_BUTTONS:
            row = TABLE[node_id]
            self.assertEqual((row["status"], row["restart"]), ("button", True), node_id)
            if node_id in frozen and frozen[node_id]["status"] == "button":
                self.assertEqual(row["kind"], frozen[node_id]["kind"], node_id)
        self.assertEqual({k: TABLE[k]["kind"] for k in ("qol.guildbank", "qol.personaltribute", "throne")},
                         {"qol.guildbank": "guildbank-switch", "qol.personaltribute": "personaltribute-switch",
                          "throne": "server-switch"})

    def test_plans_use_what_the_public_cli_passes(self):
        env = lambda i, s="on": switchctl.plan(NODES, i, s).env  # noqa: E731
        self.assertEqual(env("qol.hott"), {"HOTT": "on"})
        self.assertEqual(env("parcels.bank", "off"), {"PARCELBANK": "off"})
        self.assertEqual(env("extras.gd_pom_castle"), {"GD_POM_CASTLE": "on"})
        self.assertEqual(env("mercs_a.system"), {"MERCS_A": "root=on"})
        self.assertEqual(env("mercs_a.cleric", "off"), {"MERCS_A": "cleric=off"})

    def test_policy_shape_matches_the_frozen_fixture(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(switchctl, "_buttons_on", return_value=True), \
                mock.patch.object(switchctl, "_players", return_value=0), \
                mock.patch("parallax_eqemu.hotzones_command.capability_status", return_value=False):
            self.assertEqual(switchctl.main(["--policy", "--json"]), 0)
        policy, frozen = json.loads(out.getvalue()), fixture("policy_buttons_on.json")
        self.assertEqual(set(policy), set(frozen))
        self.assertEqual(policy["kinds"], frozen["kinds"])
        self.assertTrue(policy["buttons"])
        self.assertEqual(policy["players_online"], 0)
        for sw in policy["switches"]:
            self.assertEqual(set(sw), {"id", "kind", "restart", "source"})
        self.assertEqual({s["id"] for s in policy["switches"]}, PUBLIC_BUTTONS)
        self.assertEqual(set(policy["unavailable"]), {i for i, r in TABLE.items() if r["status"] in ("step2", "none")})


class Flow(unittest.TestCase):
    def run_main(self, argv, buttons=True, players=0, fingerprint="1"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(switchctl, "_log"), \
                mock.patch.object(switchctl, "_buttons_on", return_value=buttons), \
                mock.patch.object(switchctl, "_buttons_unreadable", return_value=None), \
                mock.patch.object(switchctl, "_players", return_value=players), \
                mock.patch.object(switchctl, "_fingerprint", return_value=fingerprint):
            code = switchctl.main(argv)
        return code, out.getvalue()

    def test_preview_then_confirm_runs_one_era_run(self):
        code, out = self.run_main(["--id", "qol.hott", "--state", "off", "--dry-run", "--json"])
        self.assertEqual(code, 0, out)
        preview = json.loads(out)
        self.assertTrue(preview["restart"])
        self.assertEqual(preview["result"], "dry-run")
        with mock.patch.object(switchctl, "_execute", return_value=0) as execute:
            code, out = self.run_main(["--id", "qol.hott", "--state", "off", "--confirm", preview["confirm"], "--json"])
        self.assertEqual(code, 0, out)
        execute.assert_called_once()
        self.assertEqual(execute.call_args[0][0].env, {"HOTT": "off"})

    def test_a_changed_state_refuses_the_old_token(self):
        _, out = self.run_main(["--id", "parcels", "--state", "off", "--dry-run", "--json"])
        token = json.loads(out)["confirm"]
        with mock.patch.object(switchctl, "_execute") as execute:
            code, _ = self.run_main(["--id", "parcels", "--state", "off", "--confirm", token, "--json"], fingerprint="0")
        self.assertEqual(code, 2)
        execute.assert_not_called()

    def test_players_buttons_off_and_unknown_switches_refuse(self):
        for argv, kw in ((["--id", "throne", "--state", "on", "--dry-run", "--json"], {"players": 3}),
                         (["--id", "throne", "--state", "on", "--dry-run", "--json"], {"players": None}),
                         (["--id", "throne", "--state", "on", "--dry-run", "--json"], {"buttons": False}),
                         (["--id", "events.halloween", "--state", "on", "--dry-run", "--json"], {}),
                         (["--id", "aa.later.origin", "--state", "on", "--dry-run", "--json"], {}),
                         (["--id", "nope", "--state", "on", "--dry-run", "--json"], {})):
            with mock.patch.object(switchctl, "_execute") as execute:
                code, out = self.run_main(argv, **kw)
            self.assertEqual(code, 2, (argv, kw))
            self.assertEqual(json.loads(out)["result"], "refused")
            execute.assert_not_called()

    def test_off_says_repair_not_a_command(self):
        _, out = self.run_main(["--id", "throne", "--state", "on", "--dry-run", "--json"], buttons=False)
        self.assertIn("need repair", json.loads(out)["message"])

    def test_no_force_and_a_preview_or_confirm_is_required(self):
        for argv in (["--id", "throne", "--state", "on", "--force", "--dry-run"], ["--id", "throne", "--state", "on"],
                     ["--id", "throne", "--state", "on", "--confirm", "x;y"]):
            with self.assertRaises(SystemExit):
                self.run_main(argv)

    def test_hot_zone_confirm_reports_staged_revision_without_another_probe(self):
        from parallax_eqemu import hotzones_command as command
        provider = mock.MagicMock()
        provider.authorize.return_value = None
        provider.snapshot.side_effect = [{"read": {"revision": 7}}]
        provider.begin.return_value = "public-op"
        provider.apply.return_value = "applying"
        controller = command.Controller(provider, mock.Mock())
        output = io.StringIO()
        with mock.patch.object(command.os, "geteuid", return_value=0), \
                mock.patch.object(command.binding, "load"), mock.patch.object(command, "compose") as compose, \
                mock.patch("parallax_eqemu.hotzones_backend.preview", return_value={"revision": 7}), \
                contextlib.redirect_stdout(output):
            compose.return_value.controller = controller
            code = switchctl.main(["--hotzones", "confirm", "--enabled", "on", "--zones", "58",
                                   "--bonus-percent", "75", "--confirm", "a" * 16, "--json"])
        reply = json.loads(output.getvalue())
        self.assertEqual((code, reply["result"], reply["revision"], reply["operation_id"]),
                         (0, "applying", 8, "public-op"))
        self.assertEqual(reply["effective"]["state"], "applying")
        self.assertIsNone(reply["effective"]["observed_at_utc"])
        provider.finish.assert_called_once_with(reply)

    def test_hot_zones_go_to_the_hot_zones_command(self):
        with mock.patch("parallax_eqemu.hotzones_command.main", return_value=0) as hz:
            self.assertEqual(switchctl.main(["--hotzones", "read", "--json"]), 0)
        hz.assert_called_once_with(["read", "--json"])
        self.assertEqual(switchctl.main(["--hotzones", "worker"]), 2)


if __name__ == "__main__":
    unittest.main()
