"""
Edge cases and the newer features: infeasible fairness, bad input, diminishing
returns, equity, stable re-planning, LTM, triage, team assignment and the full
supervisor pipeline.
"""

import json

import pytest

from agents.supervisor.supervisor import PipelineError, SupervisorAgent
from agents.workers.disaster_worker import DisasterAllocationWorker
from memory.ltm_store import LTMStore
from optimization import AllocationError, TeamAssigner, VolunteerAllocator
from triage import estimate_severity, parse_reports, skill_strength


def zone(zid, severity, required=None, **extra):
    z = {"id": zid, "severity": severity, **extra}
    if required is not None:
        z["required_volunteers"] = required
    return z


def allocated(result):
    return {a["zone_id"]: a["allocated"] for a in result["allocation_plan"]}


# ---------------------------------------------------------------------------
# Optimizer edge cases
# ---------------------------------------------------------------------------
class TestAllocatorEdgeCases:
    def test_zero_volunteers(self):
        r = VolunteerAllocator(fairness_weight=0.6).allocate([zone("A", 5, 4), zone("B", 3, 2)], 0)
        assert allocated(r) == {"A": 0, "B": 0}
        assert r["remaining_volunteers"] == 0

    def test_no_zones(self):
        r = VolunteerAllocator().allocate([], 10)
        assert r["allocation_plan"] == [] and r["remaining_volunteers"] == 10

    def test_zone_without_resources_gets_nobody_even_with_fairness_floor(self):
        zones = [
            zone("A", 5, 10, capacity=10, resources_available=0, min_resources_per_volunteer=2),
            zone("B", 5, 10, capacity=10),
        ]
        r = VolunteerAllocator(fairness_weight=1.0).allocate(zones, 10)
        assert allocated(r)["A"] == 0
        assert allocated(r)["B"] == 10
        assert r["fairness_relaxed"] is True

    def test_fairness_floor_above_capacity_is_relaxed_not_infeasible(self):
        # Old model: floor for A = 0.9*10*... > capacity 1 -> infeasible -> crash.
        zones = [zone("A", 9, 5, capacity=1), zone("B", 1, 20)]
        r = VolunteerAllocator(fairness_weight=0.9).allocate(zones, 10)
        assert r["solver_status"] == "Optimal"
        assert allocated(r)["A"] == 1
        assert r["fairness_relaxed"] is True

    def test_fairness_weight_above_one_is_capped(self):
        zones = [zone("A", 10, 20, capacity=20), zone("B", 5, 20, capacity=20)]
        r = VolunteerAllocator(fairness_weight=1.2).allocate(zones, 15)
        assert sum(allocated(r).values()) <= 15
        assert r["fairness_relaxed"] is True

    def test_total_demand_of_floors_exceeds_supply(self):
        zones = [zone(f"Z{i}", 1, 5) for i in range(10)]
        r = VolunteerAllocator(fairness_weight=1.0).allocate(zones, 3)
        assert sum(allocated(r).values()) == 3

    @pytest.mark.parametrize("bad", [
        ([{"severity": 3}], 5),                       # missing id
        ([zone("A", -1)], 5),                         # negative severity
        ([zone("A", "high")], 5),                     # non-numeric severity
        ([zone("A", 1), zone("A", 2)], 5),            # duplicate id
        ([zone("A", 1, capacity=-3)], 5),             # negative capacity
        ([zone("A", 1)], -1),                         # negative volunteers
        ([zone("A", 1)], 2.5),                        # fractional volunteers
    ])
    def test_invalid_input_raises(self, bad):
        with pytest.raises(AllocationError):
            VolunteerAllocator().allocate(*bad)

    def test_constructor_rejects_bad_settings(self):
        with pytest.raises(ValueError):
            VolunteerAllocator(diminishing_returns=1.0)
        with pytest.raises(ValueError):
            VolunteerAllocator(equity_weight=-1)


# ---------------------------------------------------------------------------
# New objective terms
# ---------------------------------------------------------------------------
class TestObjective:
    zones = [zone("Hi", 5, 10, capacity=10), zone("Lo", 4, 10, capacity=10)]

    def test_without_diminishing_returns_top_zone_is_filled_first(self):
        r = VolunteerAllocator().allocate(self.zones, 10)
        assert allocated(r) == {"Hi": 10, "Lo": 0}

    def test_diminishing_returns_spreads_volunteers(self):
        r = VolunteerAllocator(diminishing_returns=0.2).allocate(self.zones, 10)
        a = allocated(r)
        assert a["Lo"] > 0 and a["Hi"] >= a["Lo"]

    def test_equity_raises_worst_coverage(self):
        base = VolunteerAllocator().allocate(self.zones, 10)
        fair = VolunteerAllocator(equity_weight=2.0).allocate(self.zones, 10)
        assert fair["fairness_metrics"]["min_coverage_pct"] > base["fairness_metrics"]["min_coverage_pct"]

    def test_reassignment_penalty_keeps_plan_stable(self):
        zones = [zone("A", 5, 10, capacity=10), zone("B", 5, 10, capacity=10)]
        previous = {"A": 2, "B": 8}
        free = VolunteerAllocator(diminishing_returns=0.1).allocate(zones, 10, previous)
        sticky = VolunteerAllocator(diminishing_returns=0.1, reassignment_penalty=5).allocate(zones, 10, previous)
        assert sticky["volunteers_moved"] < free["volunteers_moved"]
        assert allocated(sticky) == previous


# ---------------------------------------------------------------------------
# Long-term memory
# ---------------------------------------------------------------------------
class TestLTM:
    def test_roundtrip_and_overwrite(self, tmp_path):
        store = LTMStore(tmp_path / "m.sqlite3")
        assert store.get("k") is None
        store.put("k", {"a": 1})
        store.put("k", {"a": 2})
        assert store.get("k") == {"a": 2} and len(store) == 1

    def test_worker_caches_and_key_includes_settings(self, tmp_path):
        task = {"zones": [zone("A", 5, 4), zone("B", 2, 4)], "available_volunteers": 6}
        w = DisasterAllocationWorker("W", "S", fairness_weight=0.0, ltm_root=tmp_path, verbose=False)
        assert w.process_task(task)["source"] == "LIVE"
        assert w.process_task(task)["source"] == "LTM"
        w2 = DisasterAllocationWorker("W", "S", fairness_weight=0.5, ltm_root=tmp_path, verbose=False)
        assert w2.process_task(task)["source"] == "LIVE"

    def test_broken_store_does_not_fail_the_task(self, tmp_path):
        w = DisasterAllocationWorker("W", "S", ltm_root=tmp_path, verbose=False)
        w.ltm.db_path = tmp_path / "missing-dir" / "x" / "db.sqlite3"  # unopenable
        r = w.process_task({"zones": [zone("A", 1, 1)], "available_volunteers": 1})
        assert r["source"] == "LIVE"


# ---------------------------------------------------------------------------
# Triage and field reports
# ---------------------------------------------------------------------------
class TestTriage:
    def test_parse_reports(self):
        text = (
            "Bridge collapsed near Sector 4, ~20 injured, gas leak reported\n"
            "# comment lines are skipped\n"
            "Riverside (41.1, -87.5): homes submerged, 150 people stranded, need boats\n"
        )
        zones = parse_reports(text)
        assert [z["id"] for z in zones] == ["R1", "R2"]
        assert zones[0]["name"] == "Sector 4" and zones[0]["estimated_victims"] == 20
        assert "Gas leaks" in zones[0]["hazards"]
        assert zones[1]["name"] == "Riverside"
        assert (zones[1]["latitude"], zones[1]["longitude"]) == (41.1, -87.5)
        assert zones[1]["estimated_victims"] == 150

    def test_severity_scales_with_damage(self):
        minor = estimate_severity({"report_text": "minor damage", "estimated_victims": 2})
        critical = estimate_severity({
            "report_text": "critical, collapse", "estimated_victims": 300,
            "hazards": ["Gas leaks", "Fire", "Debris"],
        })
        assert 1 <= minor < critical <= 5

    def test_skill_strength(self):
        s = skill_strength({"hazards": ["Chemical contamination", "Toxic fumes"]}, ["Hazmat", "Water Rescue"])
        assert set(s) == {"Hazmat"} and 0 < s["Hazmat"] < 1


# ---------------------------------------------------------------------------
# Team assignment
# ---------------------------------------------------------------------------
class TestTeams:
    def test_specialists_go_where_needed(self):
        zones = [
            zone("Fire", 5, latitude=0.0, longitude=0.0, skill_strength={"Firefighting": 0.8}),
            zone("Chem", 3, latitude=0.0, longitude=0.01, skill_strength={"Hazmat": 0.8}),
        ]
        teams = [
            {"team_id": "T1", "specialty": "Hazmat", "capacity": 3},
            {"team_id": "T2", "specialty": "Firefighting", "capacity": 3},
        ]
        r = TeamAssigner().assign(zones, teams)
        where = {a["team_id"]: a["zone_id"] for a in r["assignments"]}
        assert where == {"T1": "Chem", "T2": "Fire"}

    def test_far_teams_stay_in_reserve(self):
        zones = [zone("Z", 1, latitude=0.0, longitude=0.0, required_skills=["Hazmat"])]
        teams = [{"team_id": "T1", "specialty": "Hazmat", "latitude": 50.0, "longitude": 50.0}]
        r = TeamAssigner(distance_weight=0.05).assign(zones, teams)
        assert r["assignments"] == [] and r["unassigned_teams"] == ["T1"]

    def test_no_teams(self):
        assert TeamAssigner().assign([zone("Z", 1)], []) == {"assignments": [], "unassigned_teams": []}


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------
class TestPipeline:
    def make(self, tmp_path, **kw):
        return SupervisorAgent(ltm_root=tmp_path / "ltm", log_file=tmp_path / "log.jsonl", verbose=False, **kw)

    def test_runs_every_bundled_scenario(self, tmp_path):
        from main import load_scenarios
        sup = self.make(tmp_path)
        for sc in load_scenarios():
            r = sup.run_scenario(sc["zones"], sc["available_volunteers"], sc["response_teams"])
            total = sum(p["assigned_volunteers"] for p in r["allocation"]["allocation_plan"])
            assert total <= sc["available_volunteers"]
            assert r["teams"]["assignments"]
            assert r["explanation"]

    def test_field_reports_become_zones(self, tmp_path):
        sup = self.make(tmp_path)
        r = sup.run_scenario([zone("Z1", 4, 5)], 10, field_reports="Mall collapse near Old Town, 40 trapped")
        ids = [p["zone_id"] for p in r["allocation"]["allocation_plan"]]
        assert ids == ["Z1", "R1"]
        assert r["triage_notes"][0]["zone_id"] == "R1"

    def test_messages_are_logged_with_real_timestamps(self, tmp_path):
        sup = self.make(tmp_path)
        sup.run_scenario([zone("Z1", 4, 5)], 3)
        entries = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]
        reports = [e["data"] for e in entries if e["type"] == "completion_report"]
        assert len(reports) == 2  # triage + allocation (no teams given)
        assert all(r["timestamp"] != "..." and r["timestamp"][:4].isdigit() for r in reports)

    def test_worker_failure_surfaces_as_pipeline_error(self, tmp_path):
        sup = self.make(tmp_path)
        with pytest.raises(PipelineError, match="severity"):
            sup.run_scenario([zone("Z1", -5, 5)], 3)


def test_report_prefix_drops_leading_preposition():
    z = parse_reports("Near Old Market: people stuck under a house")[0]
    assert z["name"] == "Old Market"
