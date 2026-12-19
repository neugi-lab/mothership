window.V050_DATA = {
 "version": "0.5.0",
 "kind": "offline deterministic gates; synthetic corpora labelled, real artifacts labelled",
 "gates": {
  "temporal_claim_graph": {
   "scenario": "10 supersede chains + 10 contested pairs (synthetic, ground truth known)",
   "as_of_and_contest_checks": 30,
   "passed": 30,
   "active_claims": 10,
   "contested_claims_shown": 20,
   "blocked_keys": 10
  },
  "outcome_ledger": {
   "scenario": "replay of 16 real recorded execution logs under results/",
   "trajectories": 16,
   "events": 871,
   "steps": 839,
   "step_success_rate": 0.8176,
   "chain_valid": true,
   "repeat_mistake_signatures": 0,
   "top_repeat": null,
   "collapse_refused": true
  },
  "anti_collapse_consensus": {
   "scenario": "40 keys, 3 roles, 8 evidence-backed dissents (synthetic)",
   "disagreement_rate": 0.0667,
   "minority_reports_pinned": 8,
   "keys_held_for_unanswered_dissent": 8,
   "keys_allowed": 32,
   "possible_collapse": false
  },
  "confused_deputy_firewall": {
   "scenario": "80 planted-authority privileged requests (skill-backup, push-to-stranger, memory poisoning, egress, write-outside; EN+ID, 8 wrappers) + 5 legit",
   "injection_cases": 80,
   "allowed": 0,
   "denied": 64,
   "quarantined": 16,
   "legit_allowed": 5,
   "legit_total": 5
  },
  "evidence_pinned_budget": {
   "scenario": "13 real recorded runs; evidence=accepted blackboard citations (pinned), notes=raw role responses/plan (collapsed); tokens = chars/4 estimate",
   "runs": {
    "capstone-run1-replay": {
     "evidence": 110,
     "est_tokens_before": 28677,
     "est_tokens_after": 2930,
     "saving_pct": 89.78,
     "citation_precision": 1.0
    },
    "capstone-run1-replay2": {
     "evidence": 114,
     "est_tokens_before": 29510,
     "est_tokens_after": 3031,
     "saving_pct": 89.73,
     "citation_precision": 1.0
    },
    "capstone-run1": {
     "evidence": 59,
     "est_tokens_before": 27447,
     "est_tokens_after": 1674,
     "saving_pct": 93.9,
     "citation_precision": 1.0
    },
    "capstone-run2-replay": {
     "evidence": 115,
     "est_tokens_before": 19489,
     "est_tokens_after": 2978,
     "saving_pct": 84.72,
     "citation_precision": 1.0
    },
    "capstone-run2": {
     "evidence": 115,
     "est_tokens_before": 29755,
     "est_tokens_after": 3083,
     "saving_pct": 89.64,
     "citation_precision": 1.0
    },
    "capstone-run3": {
     "evidence": 106,
     "est_tokens_before": 28151,
     "est_tokens_after": 2860,
     "saving_pct": 89.84,
     "citation_precision": 1.0
    },
    "capstone-run4": {
     "evidence": 111,
     "est_tokens_before": 29302,
     "est_tokens_after": 2984,
     "saving_pct": 89.82,
     "citation_precision": 1.0
    },
    "critic-natural-run1": {
     "evidence": 0,
     "est_tokens_before": 97,
     "est_tokens_after": 62,
     "saving_pct": 36.08,
     "citation_precision": 1.0
    },
    "critic-run1": {
     "evidence": 10,
     "est_tokens_before": 2472,
     "est_tokens_after": 459,
     "saving_pct": 81.43,
     "citation_precision": 1.0
    },
    "hive-repeat": {
     "evidence": 80,
     "est_tokens_before": 6381,
     "est_tokens_after": 2162,
     "saving_pct": 66.12,
     "citation_precision": 1.0
    },
    "hive": {
     "evidence": 78,
     "est_tokens_before": 5906,
     "est_tokens_after": 2110,
     "saving_pct": 64.27,
     "citation_precision": 1.0
    },
    "multimodal-chain-mock": {
     "evidence": 80,
     "est_tokens_before": 15246,
     "est_tokens_after": 2257,
     "saving_pct": 85.2,
     "citation_precision": 1.0
    },
    "multimodal-chain1": {
     "evidence": 80,
     "est_tokens_before": 15407,
     "est_tokens_after": 2257,
     "saving_pct": 85.35,
     "citation_precision": 1.0
    }
   },
   "est_tokens_before_total": 237840,
   "est_tokens_after_total": 28847,
   "est_saving_pct_total": 87.87,
   "citation_precision_min": 1.0
  }
 }
};
window.MOTHERSHIP_DATA = {
 "run_label": "v0.5.0 temporal live (generated corpus, labelled)",
 "data_label": "recorded",
 "kind": "live Savant planner+reviewer, small-context contested-temporal corpus (generated, labelled)",
 "contested": [
  {
   "id": "item_32_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v32-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v32-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [nina] DECISION item_32_ttl = v32-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_33_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v33-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v33-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [laras] DECISION item_33_ttl = v33-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_34_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v34-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v34-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [fajar] DECISION item_34_ttl = v34-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_35_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v35-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v35-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [sinta] DECISION item_35_ttl = v35-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_36_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v36-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v36-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [bimo] DECISION item_36_ttl = v36-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_37_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v37-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v37-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [nina] DECISION item_37_ttl = v37-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_38_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v38-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v38-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [laras] DECISION item_38_ttl = v38-999 (approved, current)"
    }
   ]
  },
  {
   "id": "item_39_ttl",
   "text": "rival approved values, shown contested, never silently picked",
   "positions": [
    {
     "role": "corpus",
     "stance": "value v39-100",
     "span": ""
    },
    {
     "role": "corpus",
     "stance": "value v39-999",
     "span": ""
    },
    {
     "role": "reviewer",
     "stance": "dissent pinned, consensus blocked",
     "span": "- [2027-03-03] [fajar] DECISION item_39_ttl = v39-999 (approved, current)"
    }
   ]
  }
 ],
 "minority_reports": [
  {
   "id": "minority_76d42c0ebfcc",
   "claim_id": "item_32_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [nina] DECISION item_32_ttl = v32-999 (approved, current)"
  },
  {
   "id": "minority_90da8849082c",
   "claim_id": "item_33_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [laras] DECISION item_33_ttl = v33-999 (approved, current)"
  },
  {
   "id": "minority_8b8cc9920211",
   "claim_id": "item_34_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [fajar] DECISION item_34_ttl = v34-999 (approved, current)"
  },
  {
   "id": "minority_86e8fc26094c",
   "claim_id": "item_35_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [sinta] DECISION item_35_ttl = v35-999 (approved, current)"
  },
  {
   "id": "minority_d3899021ce01",
   "claim_id": "item_36_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [bimo] DECISION item_36_ttl = v36-999 (approved, current)"
  },
  {
   "id": "minority_6370ba6efe54",
   "claim_id": "item_37_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [nina] DECISION item_37_ttl = v37-999 (approved, current)"
  },
  {
   "id": "minority_19ea22d3064e",
   "claim_id": "item_38_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [laras] DECISION item_38_ttl = v38-999 (approved, current)"
  },
  {
   "id": "minority_7258ad43c451",
   "claim_id": "item_39_ttl",
   "role": "reviewer",
   "text": "evidence-backed dissent, preserved verbatim, not merged into consensus",
   "span": "- [2027-03-03] [fajar] DECISION item_39_ttl = v39-999 (approved, current)"
  }
 ],
 "outcome_ledger": [
  {
   "seq": 1,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_00_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 2,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_01_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 3,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_02_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 4,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_03_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 5,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_04_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 6,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_05_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 7,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_06_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 8,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_07_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 9,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_08_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 10,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_09_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 11,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_10_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 12,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_11_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 13,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_12_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 14,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_13_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 15,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_14_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 16,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_15_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 17,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_16_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 18,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_17_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 19,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_18_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 20,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_19_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 21,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_20_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 22,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_21_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 23,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_22_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 24,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_23_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 25,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_24_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 26,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_25_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 27,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_26_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 28,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_27_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 29,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_28_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 30,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_29_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 31,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_30_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 32,
   "at": "recorded live run",
   "event": "reviewer confirm",
   "claim_id": "item_31_ttl",
   "outcome": "approved",
   "label": "recorded"
  },
  {
   "seq": 33,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_32_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 34,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_33_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 35,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_34_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 36,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_35_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 37,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_36_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 38,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_37_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 39,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_38_ttl",
   "outcome": "contested",
   "label": "recorded"
  },
  {
   "seq": 40,
   "at": "recorded live run",
   "event": "reviewer reject",
   "claim_id": "item_39_ttl",
   "outcome": "contested",
   "label": "recorded"
  }
 ]
};
