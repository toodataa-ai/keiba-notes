from __future__ import annotations
import copy
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from e2e_validation.evaluate import ValidationError, normalize_v315_for_e2e, evaluate_prediction
from e2e_validation.weekly_review_status_v1 import evaluate

class VerifiedNoBetPassTests(unittest.TestCase):
    def setUp(self):
        self.source=json.dumps({"prompt_version":"v3.13","stage":"formal_prestart","race_id":"r"})
        self.pred={"purchase_strategy_version":"v3.15","source_prediction_path":"s.json",
                   "source_prediction_proof":"input","source_prediction_sha256":hashlib.sha256(self.source.encode()).hexdigest(),
                   "_case_prediction_path":"p.json","source_race_id":"r","formal_bets":[],"ticket_count":0,
                   "purchase_decision":"pass","total_stake_yen":0,"regular_commands":[],"command_count":0,
                   "final_bets_fixed_at":"2026-11-07T09:00:00+09:00"}
        self.reg={"id":"r","scope":"jra-main","status":"predicted","prompt_version":"v3.13","e2e_prediction":"p.json",
                  "marks":{"win":"1 A","second":"2 B","third":"3 C"},"final_bets":[],"purchase_decision":"pass",
                  "total_stake_yen":0,"purchase_commands":[],"step1_fixed_at":"2026-11-07T08:00:00+09:00",
                  "final_bets_fixed_at":self.pred["final_bets_fixed_at"]}
    def project(self):
        def read_git(root,commit,path):
            return json.dumps({"races":[self.reg]}) if path=="docs/data/races.json" else self.source
        with patch("e2e_validation.evaluate.git_text",side_effect=read_git):
            return normalize_v315_for_e2e(Path("."),"purchase-publication","source-publication",self.pred)
    def test_verified_pass_stake_and_roi(self):
        snapshot=copy.deepcopy(self.pred)
        p=self.project()
        self.assertEqual(p["bets"],[])
        self.assertTrue(p["verified_no_bet_pass"])
        self.assertEqual(self.pred,snapshot)
        m=evaluate_prediction(p,{"race_id":"r","finish_order":[1,2,3],"settlements":{}})
        self.assertEqual((m["stake_yen"],m["payout_yen"],m["roi_pct"]),(0,0,None))
    def test_missing_decision_refused(self):
        del self.pred["purchase_decision"]
        with self.assertRaises(ValidationError): self.project()
    def test_missing_ticket_list_refused(self):
        del self.pred["formal_bets"]
        with self.assertRaises(ValidationError): self.project()
    def test_registry_buy_or_nonzero_stake_refused(self):
        for k,v in [("purchase_decision","buy"),("total_stake_yen",100),("final_bets",[{}]),("purchase_commands",[{}])]:
            self.reg[k]=v
            with self.assertRaises(ValidationError): self.project()
            self.reg[k]={"purchase_decision":"pass","total_stake_yen":0,"final_bets":[],"purchase_commands":[]}[k]
    def test_malformed_settlements_refused(self):
        p=self.project()
        for v in (None,{"B01":100},[]):
            with self.assertRaises(ValidationError):
                evaluate_prediction(p,{"race_id":"r","finish_order":[1,2,3],"settlements":v})
    def test_week_gate_needs_strict_proof_and_real_empty_settlement(self):
        self.reg.update(status="reviewed",result={"official_url":"official"},settlements=[],review="complete",
                        e2e_case="case.json",performance={"stake_yen":0,"payout_yen":0,"profit_yen":0,
                                                          "roi_pct":None,"ticket_hit":None})
        cases={"errors":[],"entries":[{"race_id":"r","grade":"prospective_strict","proof":{"read_from_proof_commit":True}}],
               "comparison":{"state":"insufficient_data"}}
        cal={"meetings":[{"meeting_id":"m","dates":["2026-11-07"],"expected_main_race_ids":["r"]}]}
        def state():
            return evaluate({"races":[self.reg]},cases,{},cal,"v3.13")["meetings"][0]["weekly_improvement_decision"]
        self.assertEqual(state(),"no_change")
        self.reg["settlements"]=None
        self.assertEqual(state(),"not_evaluated")
        self.reg["settlements"]=[]
        cases["entries"]=[]
        self.assertEqual(state(),"not_evaluated")

if __name__=="__main__":
    unittest.main()
