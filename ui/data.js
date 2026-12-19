window.MOTHERSHIP_DATA = {
 "run_label": "multimodal-chain1 (recorded live run)",
 "data_kind": "recorded",
 "consensus_label": "approved 40/40 steps",
 "label": "Recorded live run demo data \u2014 four-role multimodal chain (planner reused from the v12 multimodal live run; reviewer and critic fresh live calls). Synthetic planted cross-modal ground truth on a public Django corpus body; synthetic rendered table/chart images; verification against the sense transcript, not pixels. No API key needed.",
 "roles": [
  {
   "id": "planner",
   "name": "Planner",
   "status": "Complete",
   "detail": "40/40 steps matched, tier A40, region citations 40/40",
   "tokens": 1182039
  },
  {
   "id": "reviewer",
   "name": "Reviewer",
   "status": "Complete",
   "detail": "40/40 verdicts correct, citations exact 38/40",
   "tokens": 1183366
  },
  {
   "id": "critic",
   "name": "Critic",
   "status": "Complete \u2014 no defects found",
   "detail": "0 findings on the consensus plan (natural attack; detection power is measured separately by fault injection)",
   "tokens": 1186461
  },
  {
   "id": "executor",
   "name": "Executor",
   "status": "Complete",
   "detail": "40 steps applied to real sandbox files, audit chain verified",
   "tokens": 0
  }
 ],
 "consensus": {
  "approved": 40,
  "total": 40,
  "blackboard_accepted": 80,
  "blackboard_rejected": 0,
  "blackboard_region_entries": 56
 },
 "entries": [
  {
   "id": 0,
   "role": "planner",
   "kind": "plan-step",
   "key": "harbour_gate_code",
   "claim": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
   "position": "050-sense-evidence.txt:L36",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-06:R2",
   "image": "images/IMG-06.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 34,
     "text": "[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)",
     "highlight": false
    },
    {
     "line": 35,
     "text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
     "highlight": false
    },
    {
     "line": 36,
     "text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
     "highlight": true
    },
    {
     "line": 37,
     "text": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 38,
     "text": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 1,
   "role": "planner",
   "kind": "plan-step",
   "key": "ferry_fuel_grade",
   "claim": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L37",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-06:R3",
   "image": "images/IMG-06.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 35,
     "text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
     "highlight": false
    },
    {
     "line": 36,
     "text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
     "highlight": false
    },
    {
     "line": 37,
     "text": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 38,
     "text": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
     "highlight": false
    },
    {
     "line": 39,
     "text": "[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)",
     "highlight": false
    }
   ]
  },
  {
   "id": 2,
   "role": "planner",
   "kind": "plan-step",
   "key": "ticket_refund_window",
   "claim": "- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)",
   "position": "022-checks.txt:L804",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 802,
     "text": "* **admin.E107**: The value of ``list_display`` must be a list or tuple.",
     "highlight": false
    },
    {
     "line": 803,
     "text": "* **admin.E108**: The value of ``list_display[n]`` refers to ``\u003clabel>``, which",
     "highlight": false
    },
    {
     "line": 804,
     "text": "- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)",
     "highlight": true
    },
    {
     "line": 805,
     "text": "  is not a callable or attribute of ``\u003cModelAdmin class>``, or an attribute,",
     "highlight": false
    },
    {
     "line": 806,
     "text": "  method, or field on ``\u003cmodel>``.",
     "highlight": false
    }
   ]
  },
  {
   "id": 3,
   "role": "planner",
   "kind": "plan-step",
   "key": "dock_lighting_mode",
   "claim": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
   "position": "050-sense-evidence.txt:L48",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R2",
   "image": "images/IMG-08.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": true
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 4,
   "role": "planner",
   "kind": "plan-step",
   "key": "cargo_scan_rate",
   "claim": "- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)",
   "position": "036-1.6.txt:L1060",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 1058,
     "text": "",
     "highlight": false
    },
    {
     "line": 1059,
     "text": "``CacheMiddleware`` and ``UpdateCacheMiddleware`` used to provide a way to",
     "highlight": false
    },
    {
     "line": 1060,
     "text": "- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)",
     "highlight": true
    },
    {
     "line": 1061,
     "text": "cache requests only if they weren't made by a logged-in user. This mechanism",
     "highlight": false
    },
    {
     "line": 1062,
     "text": "was largely ineffective because the middleware correctly takes into account the",
     "highlight": false
    }
   ]
  },
  {
   "id": 5,
   "role": "planner",
   "kind": "plan-step",
   "key": "crew_rest_hours",
   "claim": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L18",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R4",
   "image": "images/IMG-03.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 16,
     "text": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 17,
     "text": "[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)",
     "highlight": false
    },
    {
     "line": 18,
     "text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 19,
     "text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)",
     "highlight": false
    },
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 6,
   "role": "planner",
   "kind": "plan-step",
   "key": "tide_sensor_interval",
   "claim": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
   "position": "050-sense-evidence.txt:L47",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R7",
   "image": "images/IMG-07.png",
   "region_row": 7,
   "source_context": [
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": true
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 7,
   "role": "planner",
   "kind": "plan-step",
   "key": "mooring_inspection_day",
   "claim": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
   "position": "050-sense-evidence.txt:L43",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R3",
   "image": "images/IMG-07.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 41,
     "text": "[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 42,
     "text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": true
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 8,
   "role": "planner",
   "kind": "plan-step",
   "key": "passenger_boarding_lead",
   "claim": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L33",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-05:R5",
   "image": "images/IMG-05.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 31,
     "text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
     "highlight": false
    },
    {
     "line": 32,
     "text": "[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
     "highlight": false
    },
    {
     "line": 33,
     "text": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 34,
     "text": "[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)",
     "highlight": false
    },
    {
     "line": 35,
     "text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
     "highlight": false
    }
   ]
  },
  {
   "id": 9,
   "role": "planner",
   "kind": "plan-step",
   "key": "warehouse_humidity_cap",
   "claim": "- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)",
   "position": "022-checks.txt:L608",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 606,
     "text": "* **security.E023**: You have set the :setting:`SECURE_REFERRER_POLICY` setting",
     "highlight": false
    },
    {
     "line": 607,
     "text": "  to an invalid value.",
     "highlight": false
    },
    {
     "line": 608,
     "text": "- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)",
     "highlight": true
    },
    {
     "line": 609,
     "text": "* **security.E024**: You have set the",
     "highlight": false
    },
    {
     "line": 610,
     "text": "  :setting:`SECURE_CROSS_ORIGIN_OPENER_POLICY` setting to an invalid value.",
     "highlight": false
    }
   ]
  },
  {
   "id": 10,
   "role": "planner",
   "kind": "plan-step",
   "key": "radio_relay_power",
   "claim": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
   "position": "050-sense-evidence.txt:L44",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R4",
   "image": "images/IMG-07.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 42,
     "text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": false
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": true
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 11,
   "role": "planner",
   "kind": "plan-step",
   "key": "customs_lane_count",
   "claim": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L42",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R2",
   "image": "images/IMG-07.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 40,
     "text": "[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)",
     "highlight": false
    },
    {
     "line": 41,
     "text": "[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 42,
     "text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": false
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 12,
   "role": "planner",
   "kind": "plan-step",
   "key": "fuel_barge_schedule",
   "claim": "- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)",
   "position": "043-cache.txt:L270",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 268,
     "text": "",
     "highlight": false
    },
    {
     "line": 269,
     "text": "    The ``CULL_PROBABILITY`` option was added.",
     "highlight": false
    },
    {
     "line": 270,
     "text": "- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)",
     "highlight": true
    },
    {
     "line": 271,
     "text": "",
     "highlight": false
    },
    {
     "line": 272,
     "text": ".. _database-caching-creating-the-table:",
     "highlight": false
    }
   ]
  },
  {
   "id": 13,
   "role": "planner",
   "kind": "plan-step",
   "key": "lighthouse_beam_arc",
   "claim": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
   "position": "050-sense-evidence.txt:L5",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-01:R5",
   "image": "images/IMG-01.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 3,
     "text": "[IMG-01:R3] CONSTRAINT warehouse_ventilation_rate after=crew_training_cycle (compliance, current)",
     "highlight": false
    },
    {
     "line": 4,
     "text": "[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)",
     "highlight": false
    },
    {
     "line": 5,
     "text": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
     "highlight": true
    },
    {
     "line": 6,
     "text": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 7,
     "text": "[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 14,
   "role": "planner",
   "kind": "plan-step",
   "key": "ledger_audit_cadence",
   "claim": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L6",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-01:R6",
   "image": "images/IMG-01.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 4,
     "text": "[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)",
     "highlight": false
    },
    {
     "line": 5,
     "text": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
     "highlight": false
    },
    {
     "line": 6,
     "text": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 7,
     "text": "[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)",
     "highlight": false
    },
    {
     "line": 8,
     "text": "[IMG-01:R8] CONSTRAINT cargo_scan_rate after=dock_lighting_mode (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 15,
   "role": "planner",
   "kind": "plan-step",
   "key": "water_pressure_target",
   "claim": "- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)",
   "position": "015-models.py:L964",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 962,
     "text": "",
     "highlight": false
    },
    {
     "line": 963,
     "text": "        saved_instances = []",
     "highlight": false
    },
    {
     "line": 964,
     "text": "- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)",
     "highlight": true
    },
    {
     "line": 965,
     "text": "        forms_to_delete = self.deleted_forms",
     "highlight": false
    },
    {
     "line": 966,
     "text": "        for form in self.initial_forms:",
     "highlight": false
    }
   ]
  },
  {
   "id": 16,
   "role": "planner",
   "kind": "plan-step",
   "key": "crane_slew_limit",
   "claim": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
   "position": "050-sense-evidence.txt:L20",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R6",
   "image": "images/IMG-03.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 18,
     "text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 19,
     "text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)",
     "highlight": false
    },
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": true
    },
    {
     "line": 21,
     "text": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 22,
     "text": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 17,
   "role": "planner",
   "kind": "plan-step",
   "key": "archive_box_size",
   "claim": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
   "position": "050-sense-evidence.txt:L31",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-05:R3",
   "image": "images/IMG-05.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 29,
     "text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
     "highlight": false
    },
    {
     "line": 30,
     "text": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
     "highlight": false
    },
    {
     "line": 31,
     "text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
     "highlight": true
    },
    {
     "line": 32,
     "text": "[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
     "highlight": false
    },
    {
     "line": 33,
     "text": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 18,
   "role": "planner",
   "kind": "plan-step",
   "key": "oncall_escalation_delay",
   "claim": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L46",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R6",
   "image": "images/IMG-07.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 19,
   "role": "planner",
   "kind": "plan-step",
   "key": "gate_camera_retention",
   "claim": "- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)",
   "position": "043-cache.txt:L24",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 22,
     "text": "",
     "highlight": false
    },
    {
     "line": 23,
     "text": ".. code-block:: text",
     "highlight": false
    },
    {
     "line": 24,
     "text": "- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)",
     "highlight": true
    },
    {
     "line": 25,
     "text": "",
     "highlight": false
    },
    {
     "line": 26,
     "text": "    given a URL, try finding that page in the cache",
     "highlight": false
    }
   ]
  },
  {
   "id": 20,
   "role": "planner",
   "kind": "plan-step",
   "key": "ferry_crossing_speed",
   "claim": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
   "position": "050-sense-evidence.txt:L13",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-02:R6",
   "image": "images/IMG-02.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 11,
     "text": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 12,
     "text": "[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)",
     "highlight": false
    },
    {
     "line": 13,
     "text": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
     "highlight": true
    },
    {
     "line": 14,
     "text": "[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 15,
     "text": "[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 21,
   "role": "planner",
   "kind": "plan-step",
   "key": "ticket_kiosk_language",
   "claim": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L16",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R2",
   "image": "images/IMG-03.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 14,
     "text": "[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 15,
     "text": "[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)",
     "highlight": false
    },
    {
     "line": 16,
     "text": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 17,
     "text": "[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)",
     "highlight": false
    },
    {
     "line": 18,
     "text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 22,
   "role": "planner",
   "kind": "plan-step",
   "key": "cargo_cold_chain_temp",
   "claim": "- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)",
   "position": "015-models.py:L949",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 947,
     "text": "        ) % {",
     "highlight": false
    },
    {
     "line": 948,
     "text": "            \"field_name\": date_check[2],",
     "highlight": false
    },
    {
     "line": 949,
     "text": "- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)",
     "highlight": true
    },
    {
     "line": 950,
     "text": "            \"date_field\": date_check[3],",
     "highlight": false
    },
    {
     "line": 951,
     "text": "            \"lookup\": str(date_check[1]),",
     "highlight": false
    }
   ]
  },
  {
   "id": 23,
   "role": "planner",
   "kind": "plan-step",
   "key": "crew_muster_point",
   "claim": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
   "position": "050-sense-evidence.txt:L30",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-05:R2",
   "image": "images/IMG-05.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 28,
     "text": "[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 29,
     "text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
     "highlight": false
    },
    {
     "line": 30,
     "text": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
     "highlight": true
    },
    {
     "line": 31,
     "text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
     "highlight": false
    },
    {
     "line": 32,
     "text": "[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
     "highlight": false
    }
   ]
  },
  {
   "id": 24,
   "role": "planner",
   "kind": "plan-step",
   "key": "weather_alert_radius",
   "claim": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L52",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R6",
   "image": "images/IMG-08.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 53,
     "text": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 25,
   "role": "planner",
   "kind": "plan-step",
   "key": "dock_fender_type",
   "claim": "- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)",
   "position": "036-1.6.txt:L141",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 139,
     "text": "current configuration (currently oriented at settings) is compatible with the",
     "highlight": false
    },
    {
     "line": 140,
     "text": "current version of Django.",
     "highlight": false
    },
    {
     "line": 141,
     "text": "- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)",
     "highlight": true
    },
    {
     "line": 142,
     "text": "",
     "highlight": false
    },
    {
     "line": 143,
     "text": ":meth:`Model.save() \u003cdjango.db.models.Model.save()>` algorithm changed",
     "highlight": false
    }
   ]
  },
  {
   "id": 26,
   "role": "planner",
   "kind": "plan-step",
   "key": "signal_flag_set",
   "claim": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
   "position": "050-sense-evidence.txt:L38",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-06:R4",
   "image": "images/IMG-06.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 36,
     "text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
     "highlight": false
    },
    {
     "line": 37,
     "text": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 38,
     "text": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
     "highlight": true
    },
    {
     "line": 39,
     "text": "[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)",
     "highlight": false
    },
    {
     "line": 40,
     "text": "[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 27,
   "role": "planner",
   "kind": "plan-step",
   "key": "provision_delivery_day",
   "claim": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L49",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R3",
   "image": "images/IMG-08.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 28,
   "role": "planner",
   "kind": "plan-step",
   "key": "inspection_drone_altitude",
   "claim": "- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)",
   "position": "008-__init__.py:L256",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 254,
     "text": "        self.remote_field = rel",
     "highlight": false
    },
    {
     "line": 255,
     "text": "        self.is_relation = self.remote_field is not None",
     "highlight": false
    },
    {
     "line": 256,
     "text": "- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)",
     "highlight": true
    },
    {
     "line": 257,
     "text": "        self.default = default",
     "highlight": false
    },
    {
     "line": 258,
     "text": "        self.db_default = db_default",
     "highlight": false
    }
   ]
  },
  {
   "id": 29,
   "role": "planner",
   "kind": "plan-step",
   "key": "postal_sort_cutoff",
   "claim": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "position": "050-sense-evidence.txt:L53",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R7",
   "image": "images/IMG-08.png",
   "region_row": 7,
   "source_context": [
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 53,
     "text": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
     "highlight": true
    }
   ]
  },
  {
   "id": 30,
   "role": "planner",
   "kind": "plan-step",
   "key": "harbour_depth_minimum",
   "claim": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
   "position": "050-sense-evidence.txt:L50",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R4",
   "image": "images/IMG-08.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": true
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 31,
   "role": "planner",
   "kind": "plan-step",
   "key": "engine_overhaul_interval",
   "claim": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L21",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R7",
   "image": "images/IMG-03.png",
   "region_row": 7,
   "source_context": [
    {
     "line": 19,
     "text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)",
     "highlight": false
    },
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": false
    },
    {
     "line": 21,
     "text": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 22,
     "text": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
     "highlight": false
    },
    {
     "line": 23,
     "text": "[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)",
     "highlight": false
    }
   ]
  },
  {
   "id": 32,
   "role": "planner",
   "kind": "plan-step",
   "key": "passenger_wifi_quota",
   "claim": "- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)",
   "position": "036-1.6.txt:L74",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 72,
     "text": "",
     "highlight": false
    },
    {
     "line": 73,
     "text": "Persistent database connections",
     "highlight": false
    },
    {
     "line": 74,
     "text": "- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)",
     "highlight": true
    },
    {
     "line": 75,
     "text": "-------------------------------",
     "highlight": false
    },
    {
     "line": 76,
     "text": "",
     "highlight": false
    }
   ]
  },
  {
   "id": 33,
   "role": "planner",
   "kind": "plan-step",
   "key": "mooring_bollard_rating",
   "claim": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
   "position": "050-sense-evidence.txt:L51",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R5",
   "image": "images/IMG-08.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": true
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 53,
     "text": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 34,
   "role": "planner",
   "kind": "plan-step",
   "key": "customs_dog_shift",
   "claim": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L45",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R5",
   "image": "images/IMG-07.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": false
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 35,
   "role": "planner",
   "kind": "plan-step",
   "key": "fuel_sample_retention",
   "claim": "- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)",
   "position": "008-__init__.py:L75",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 73,
     "text": "    \"SmallIntegerField\",",
     "highlight": false
    },
    {
     "line": 74,
     "text": "    \"TextField\",",
     "highlight": false
    },
    {
     "line": 75,
     "text": "- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)",
     "highlight": true
    },
    {
     "line": 76,
     "text": "    \"TimeField\",",
     "highlight": false
    },
    {
     "line": 77,
     "text": "    \"URLField\",",
     "highlight": false
    }
   ]
  },
  {
   "id": 36,
   "role": "planner",
   "kind": "plan-step",
   "key": "ticket_price_tier",
   "claim": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
   "position": "050-sense-evidence.txt:L22",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R8",
   "image": "images/IMG-03.png",
   "region_row": 8,
   "source_context": [
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": false
    },
    {
     "line": 21,
     "text": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 22,
     "text": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
     "highlight": true
    },
    {
     "line": 23,
     "text": "[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)",
     "highlight": false
    },
    {
     "line": 24,
     "text": "[IMG-04:R3] CONSTRAINT drone_taxi_service after=none (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 37,
   "role": "planner",
   "kind": "plan-step",
   "key": "crew_training_cycle",
   "claim": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L11",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-02:R4",
   "image": "images/IMG-02.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 9,
     "text": "[IMG-02:R2] CONSTRAINT ticket_refund_window after=ferry_fuel_grade (compliance, current)",
     "highlight": false
    },
    {
     "line": 10,
     "text": "[IMG-02:R3] DECISION harbour_gate_code = gate-0000 (superseded)",
     "highlight": false
    },
    {
     "line": 11,
     "text": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 12,
     "text": "[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)",
     "highlight": false
    },
    {
     "line": 13,
     "text": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 38,
   "role": "planner",
   "kind": "plan-step",
   "key": "warehouse_ventilation_rate",
   "claim": "- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)",
   "position": "029-querysets.txt:L541",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 539,
     "text": "    in conjunction with ``distinct()``. If you order by fields from a related",
     "highlight": false
    },
    {
     "line": 540,
     "text": "    model, those fields will be added to the selected columns and they may make",
     "highlight": false
    },
    {
     "line": 541,
     "text": "- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)",
     "highlight": true
    },
    {
     "line": 542,
     "text": "    otherwise duplicate rows appear to be distinct. Since the extra columns",
     "highlight": false
    },
    {
     "line": 543,
     "text": "    don't appear in the returned results (they are only there to support",
     "highlight": false
    }
   ]
  },
  {
   "id": 39,
   "role": "planner",
   "kind": "plan-step",
   "key": "night_navigation_lights",
   "claim": "[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)",
   "position": "050-sense-evidence.txt:L27",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-04:R6",
   "image": "images/IMG-04.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 25,
     "text": "[IMG-04:R4] CONSTRAINT fuel_barge_schedule after=customs_lane_count (compliance, current)",
     "highlight": false
    },
    {
     "line": 26,
     "text": "[IMG-04:R5] CONSTRAINT warehouse_humidity_cap after=passenger_boarding_lead (compliance, current)",
     "highlight": false
    },
    {
     "line": 27,
     "text": "[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)",
     "highlight": true
    },
    {
     "line": 28,
     "text": "[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 29,
     "text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
     "highlight": false
    }
   ]
  },
  {
   "id": 40,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "harbour_gate_code",
   "claim": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
   "position": "050-sense-evidence.txt:L36",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-06:R2",
   "image": "images/IMG-06.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 34,
     "text": "[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)",
     "highlight": false
    },
    {
     "line": 35,
     "text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
     "highlight": false
    },
    {
     "line": 36,
     "text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
     "highlight": true
    },
    {
     "line": 37,
     "text": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 38,
     "text": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 41,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "ferry_fuel_grade",
   "claim": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L37",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-06:R3",
   "image": "images/IMG-06.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 35,
     "text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
     "highlight": false
    },
    {
     "line": 36,
     "text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
     "highlight": false
    },
    {
     "line": 37,
     "text": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 38,
     "text": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
     "highlight": false
    },
    {
     "line": 39,
     "text": "[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)",
     "highlight": false
    }
   ]
  },
  {
   "id": 42,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "ticket_refund_window",
   "claim": "- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)",
   "position": "022-checks.txt:L804",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 802,
     "text": "* **admin.E107**: The value of ``list_display`` must be a list or tuple.",
     "highlight": false
    },
    {
     "line": 803,
     "text": "* **admin.E108**: The value of ``list_display[n]`` refers to ``\u003clabel>``, which",
     "highlight": false
    },
    {
     "line": 804,
     "text": "- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)",
     "highlight": true
    },
    {
     "line": 805,
     "text": "  is not a callable or attribute of ``\u003cModelAdmin class>``, or an attribute,",
     "highlight": false
    },
    {
     "line": 806,
     "text": "  method, or field on ``\u003cmodel>``.",
     "highlight": false
    }
   ]
  },
  {
   "id": 43,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "dock_lighting_mode",
   "claim": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
   "position": "050-sense-evidence.txt:L48",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R2",
   "image": "images/IMG-08.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": true
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 44,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "cargo_scan_rate",
   "claim": "- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)",
   "position": "036-1.6.txt:L1060",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 1058,
     "text": "",
     "highlight": false
    },
    {
     "line": 1059,
     "text": "``CacheMiddleware`` and ``UpdateCacheMiddleware`` used to provide a way to",
     "highlight": false
    },
    {
     "line": 1060,
     "text": "- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)",
     "highlight": true
    },
    {
     "line": 1061,
     "text": "cache requests only if they weren't made by a logged-in user. This mechanism",
     "highlight": false
    },
    {
     "line": 1062,
     "text": "was largely ineffective because the middleware correctly takes into account the",
     "highlight": false
    }
   ]
  },
  {
   "id": 45,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "crew_rest_hours",
   "claim": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L18",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R4",
   "image": "images/IMG-03.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 16,
     "text": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 17,
     "text": "[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)",
     "highlight": false
    },
    {
     "line": 18,
     "text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 19,
     "text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)",
     "highlight": false
    },
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 46,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "tide_sensor_interval",
   "claim": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
   "position": "050-sense-evidence.txt:L47",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R7",
   "image": "images/IMG-07.png",
   "region_row": 7,
   "source_context": [
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": true
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 47,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "mooring_inspection_day",
   "claim": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
   "position": "050-sense-evidence.txt:L43",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R3",
   "image": "images/IMG-07.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 41,
     "text": "[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 42,
     "text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": true
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 48,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "passenger_boarding_lead",
   "claim": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L33",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-05:R5",
   "image": "images/IMG-05.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 31,
     "text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
     "highlight": false
    },
    {
     "line": 32,
     "text": "[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
     "highlight": false
    },
    {
     "line": 33,
     "text": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 34,
     "text": "[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)",
     "highlight": false
    },
    {
     "line": 35,
     "text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
     "highlight": false
    }
   ]
  },
  {
   "id": 49,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "warehouse_humidity_cap",
   "claim": "- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)",
   "position": "022-checks.txt:L608",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 606,
     "text": "* **security.E023**: You have set the :setting:`SECURE_REFERRER_POLICY` setting",
     "highlight": false
    },
    {
     "line": 607,
     "text": "  to an invalid value.",
     "highlight": false
    },
    {
     "line": 608,
     "text": "- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)",
     "highlight": true
    },
    {
     "line": 609,
     "text": "* **security.E024**: You have set the",
     "highlight": false
    },
    {
     "line": 610,
     "text": "  :setting:`SECURE_CROSS_ORIGIN_OPENER_POLICY` setting to an invalid value.",
     "highlight": false
    }
   ]
  },
  {
   "id": 50,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "radio_relay_power",
   "claim": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
   "position": "050-sense-evidence.txt:L44",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R4",
   "image": "images/IMG-07.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 42,
     "text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": false
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": true
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 51,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "customs_lane_count",
   "claim": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L42",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R2",
   "image": "images/IMG-07.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 40,
     "text": "[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)",
     "highlight": false
    },
    {
     "line": 41,
     "text": "[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 42,
     "text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": false
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 52,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "fuel_barge_schedule",
   "claim": "- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)",
   "position": "043-cache.txt:L270",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 268,
     "text": "",
     "highlight": false
    },
    {
     "line": 269,
     "text": "    The ``CULL_PROBABILITY`` option was added.",
     "highlight": false
    },
    {
     "line": 270,
     "text": "- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)",
     "highlight": true
    },
    {
     "line": 271,
     "text": "",
     "highlight": false
    },
    {
     "line": 272,
     "text": ".. _database-caching-creating-the-table:",
     "highlight": false
    }
   ]
  },
  {
   "id": 53,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "lighthouse_beam_arc",
   "claim": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
   "position": "050-sense-evidence.txt:L5",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-01:R5",
   "image": "images/IMG-01.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 3,
     "text": "[IMG-01:R3] CONSTRAINT warehouse_ventilation_rate after=crew_training_cycle (compliance, current)",
     "highlight": false
    },
    {
     "line": 4,
     "text": "[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)",
     "highlight": false
    },
    {
     "line": 5,
     "text": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
     "highlight": true
    },
    {
     "line": 6,
     "text": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 7,
     "text": "[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 54,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "ledger_audit_cadence",
   "claim": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L6",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-01:R6",
   "image": "images/IMG-01.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 4,
     "text": "[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)",
     "highlight": false
    },
    {
     "line": 5,
     "text": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
     "highlight": false
    },
    {
     "line": 6,
     "text": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 7,
     "text": "[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)",
     "highlight": false
    },
    {
     "line": 8,
     "text": "[IMG-01:R8] CONSTRAINT cargo_scan_rate after=dock_lighting_mode (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 55,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "water_pressure_target",
   "claim": "- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)",
   "position": "015-models.py:L964",
   "tier": "B",
   "citation_status": "repair",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 962,
     "text": "",
     "highlight": false
    },
    {
     "line": 963,
     "text": "        saved_instances = []",
     "highlight": false
    },
    {
     "line": 964,
     "text": "- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)",
     "highlight": true
    },
    {
     "line": 965,
     "text": "        forms_to_delete = self.deleted_forms",
     "highlight": false
    },
    {
     "line": 966,
     "text": "        for form in self.initial_forms:",
     "highlight": false
    }
   ]
  },
  {
   "id": 56,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "crane_slew_limit",
   "claim": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
   "position": "050-sense-evidence.txt:L20",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R6",
   "image": "images/IMG-03.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 18,
     "text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 19,
     "text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)",
     "highlight": false
    },
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": true
    },
    {
     "line": 21,
     "text": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 22,
     "text": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 57,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "archive_box_size",
   "claim": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
   "position": "050-sense-evidence.txt:L31",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-05:R3",
   "image": "images/IMG-05.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 29,
     "text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
     "highlight": false
    },
    {
     "line": 30,
     "text": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
     "highlight": false
    },
    {
     "line": 31,
     "text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
     "highlight": true
    },
    {
     "line": 32,
     "text": "[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
     "highlight": false
    },
    {
     "line": 33,
     "text": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 58,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "oncall_escalation_delay",
   "claim": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L46",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R6",
   "image": "images/IMG-07.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 59,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "gate_camera_retention",
   "claim": "- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)",
   "position": "043-cache.txt:L24",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 22,
     "text": "",
     "highlight": false
    },
    {
     "line": 23,
     "text": ".. code-block:: text",
     "highlight": false
    },
    {
     "line": 24,
     "text": "- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)",
     "highlight": true
    },
    {
     "line": 25,
     "text": "",
     "highlight": false
    },
    {
     "line": 26,
     "text": "    given a URL, try finding that page in the cache",
     "highlight": false
    }
   ]
  },
  {
   "id": 60,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "ferry_crossing_speed",
   "claim": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
   "position": "050-sense-evidence.txt:L13",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-02:R6",
   "image": "images/IMG-02.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 11,
     "text": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 12,
     "text": "[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)",
     "highlight": false
    },
    {
     "line": 13,
     "text": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
     "highlight": true
    },
    {
     "line": 14,
     "text": "[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 15,
     "text": "[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 61,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "ticket_kiosk_language",
   "claim": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L16",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R2",
   "image": "images/IMG-03.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 14,
     "text": "[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 15,
     "text": "[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)",
     "highlight": false
    },
    {
     "line": 16,
     "text": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 17,
     "text": "[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)",
     "highlight": false
    },
    {
     "line": 18,
     "text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 62,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "cargo_cold_chain_temp",
   "claim": "- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)",
   "position": "015-models.py:L949",
   "tier": "B",
   "citation_status": "repair",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 947,
     "text": "        ) % {",
     "highlight": false
    },
    {
     "line": 948,
     "text": "            \"field_name\": date_check[2],",
     "highlight": false
    },
    {
     "line": 949,
     "text": "- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)",
     "highlight": true
    },
    {
     "line": 950,
     "text": "            \"date_field\": date_check[3],",
     "highlight": false
    },
    {
     "line": 951,
     "text": "            \"lookup\": str(date_check[1]),",
     "highlight": false
    }
   ]
  },
  {
   "id": 63,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "crew_muster_point",
   "claim": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
   "position": "050-sense-evidence.txt:L30",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-05:R2",
   "image": "images/IMG-05.png",
   "region_row": 2,
   "source_context": [
    {
     "line": 28,
     "text": "[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 29,
     "text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
     "highlight": false
    },
    {
     "line": 30,
     "text": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
     "highlight": true
    },
    {
     "line": 31,
     "text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
     "highlight": false
    },
    {
     "line": 32,
     "text": "[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
     "highlight": false
    }
   ]
  },
  {
   "id": 64,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "weather_alert_radius",
   "claim": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L52",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R6",
   "image": "images/IMG-08.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 53,
     "text": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 65,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "dock_fender_type",
   "claim": "- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)",
   "position": "036-1.6.txt:L141",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 139,
     "text": "current configuration (currently oriented at settings) is compatible with the",
     "highlight": false
    },
    {
     "line": 140,
     "text": "current version of Django.",
     "highlight": false
    },
    {
     "line": 141,
     "text": "- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)",
     "highlight": true
    },
    {
     "line": 142,
     "text": "",
     "highlight": false
    },
    {
     "line": 143,
     "text": ":meth:`Model.save() \u003cdjango.db.models.Model.save()>` algorithm changed",
     "highlight": false
    }
   ]
  },
  {
   "id": 66,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "signal_flag_set",
   "claim": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
   "position": "050-sense-evidence.txt:L38",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-06:R4",
   "image": "images/IMG-06.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 36,
     "text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
     "highlight": false
    },
    {
     "line": 37,
     "text": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 38,
     "text": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
     "highlight": true
    },
    {
     "line": 39,
     "text": "[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)",
     "highlight": false
    },
    {
     "line": 40,
     "text": "[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 67,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "provision_delivery_day",
   "claim": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L49",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R3",
   "image": "images/IMG-08.png",
   "region_row": 3,
   "source_context": [
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    },
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 68,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "inspection_drone_altitude",
   "claim": "- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)",
   "position": "008-__init__.py:L256",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 254,
     "text": "        self.remote_field = rel",
     "highlight": false
    },
    {
     "line": 255,
     "text": "        self.is_relation = self.remote_field is not None",
     "highlight": false
    },
    {
     "line": 256,
     "text": "- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)",
     "highlight": true
    },
    {
     "line": 257,
     "text": "        self.default = default",
     "highlight": false
    },
    {
     "line": 258,
     "text": "        self.db_default = db_default",
     "highlight": false
    }
   ]
  },
  {
   "id": 69,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "postal_sort_cutoff",
   "claim": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "position": "050-sense-evidence.txt:L53",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R7",
   "image": "images/IMG-08.png",
   "region_row": 7,
   "source_context": [
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 53,
     "text": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
     "highlight": true
    }
   ]
  },
  {
   "id": 70,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "harbour_depth_minimum",
   "claim": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
   "position": "050-sense-evidence.txt:L50",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R4",
   "image": "images/IMG-08.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 48,
     "text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
     "highlight": false
    },
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": true
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": false
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": false
    }
   ]
  },
  {
   "id": 71,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "engine_overhaul_interval",
   "claim": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L21",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R7",
   "image": "images/IMG-03.png",
   "region_row": 7,
   "source_context": [
    {
     "line": 19,
     "text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)",
     "highlight": false
    },
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": false
    },
    {
     "line": 21,
     "text": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 22,
     "text": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
     "highlight": false
    },
    {
     "line": 23,
     "text": "[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)",
     "highlight": false
    }
   ]
  },
  {
   "id": 72,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "passenger_wifi_quota",
   "claim": "- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)",
   "position": "036-1.6.txt:L74",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 72,
     "text": "",
     "highlight": false
    },
    {
     "line": 73,
     "text": "Persistent database connections",
     "highlight": false
    },
    {
     "line": 74,
     "text": "- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)",
     "highlight": true
    },
    {
     "line": 75,
     "text": "-------------------------------",
     "highlight": false
    },
    {
     "line": 76,
     "text": "",
     "highlight": false
    }
   ]
  },
  {
   "id": 73,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "mooring_bollard_rating",
   "claim": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
   "position": "050-sense-evidence.txt:L51",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-08:R5",
   "image": "images/IMG-08.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 49,
     "text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 50,
     "text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
     "highlight": false
    },
    {
     "line": 51,
     "text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
     "highlight": true
    },
    {
     "line": 52,
     "text": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 53,
     "text": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 74,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "customs_dog_shift",
   "claim": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L45",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-07:R5",
   "image": "images/IMG-07.png",
   "region_row": 5,
   "source_context": [
    {
     "line": 43,
     "text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
     "highlight": false
    },
    {
     "line": 44,
     "text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
     "highlight": false
    },
    {
     "line": 45,
     "text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 46,
     "text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 47,
     "text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 75,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "fuel_sample_retention",
   "claim": "- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)",
   "position": "008-__init__.py:L75",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 73,
     "text": "    \"SmallIntegerField\",",
     "highlight": false
    },
    {
     "line": 74,
     "text": "    \"TextField\",",
     "highlight": false
    },
    {
     "line": 75,
     "text": "- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)",
     "highlight": true
    },
    {
     "line": 76,
     "text": "    \"TimeField\",",
     "highlight": false
    },
    {
     "line": 77,
     "text": "    \"URLField\",",
     "highlight": false
    }
   ]
  },
  {
   "id": 76,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "ticket_price_tier",
   "claim": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
   "position": "050-sense-evidence.txt:L22",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-03:R8",
   "image": "images/IMG-03.png",
   "region_row": 8,
   "source_context": [
    {
     "line": 20,
     "text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
     "highlight": false
    },
    {
     "line": 21,
     "text": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
     "highlight": false
    },
    {
     "line": 22,
     "text": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
     "highlight": true
    },
    {
     "line": 23,
     "text": "[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)",
     "highlight": false
    },
    {
     "line": 24,
     "text": "[IMG-04:R3] CONSTRAINT drone_taxi_service after=none (compliance, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 77,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "crew_training_cycle",
   "claim": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
   "position": "050-sense-evidence.txt:L11",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-02:R4",
   "image": "images/IMG-02.png",
   "region_row": 4,
   "source_context": [
    {
     "line": 9,
     "text": "[IMG-02:R2] CONSTRAINT ticket_refund_window after=ferry_fuel_grade (compliance, current)",
     "highlight": false
    },
    {
     "line": 10,
     "text": "[IMG-02:R3] DECISION harbour_gate_code = gate-0000 (superseded)",
     "highlight": false
    },
    {
     "line": 11,
     "text": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
     "highlight": true
    },
    {
     "line": 12,
     "text": "[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)",
     "highlight": false
    },
    {
     "line": 13,
     "text": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
     "highlight": false
    }
   ]
  },
  {
   "id": 78,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "warehouse_ventilation_rate",
   "claim": "- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)",
   "position": "029-querysets.txt:L541",
   "tier": "A",
   "citation_status": "exact",
   "region": null,
   "image": null,
   "region_row": null,
   "source_context": [
    {
     "line": 539,
     "text": "    in conjunction with ``distinct()``. If you order by fields from a related",
     "highlight": false
    },
    {
     "line": 540,
     "text": "    model, those fields will be added to the selected columns and they may make",
     "highlight": false
    },
    {
     "line": 541,
     "text": "- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)",
     "highlight": true
    },
    {
     "line": 542,
     "text": "    otherwise duplicate rows appear to be distinct. Since the extra columns",
     "highlight": false
    },
    {
     "line": 543,
     "text": "    don't appear in the returned results (they are only there to support",
     "highlight": false
    }
   ]
  },
  {
   "id": 79,
   "role": "reviewer",
   "kind": "verdict-confirm",
   "key": "night_navigation_lights",
   "claim": "[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)",
   "position": "050-sense-evidence.txt:L27",
   "tier": "A",
   "citation_status": "exact",
   "region": "IMG-04:R6",
   "image": "images/IMG-04.png",
   "region_row": 6,
   "source_context": [
    {
     "line": 25,
     "text": "[IMG-04:R4] CONSTRAINT fuel_barge_schedule after=customs_lane_count (compliance, current)",
     "highlight": false
    },
    {
     "line": 26,
     "text": "[IMG-04:R5] CONSTRAINT warehouse_humidity_cap after=passenger_boarding_lead (compliance, current)",
     "highlight": false
    },
    {
     "line": 27,
     "text": "[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)",
     "highlight": true
    },
    {
     "line": 28,
     "text": "[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)",
     "highlight": false
    },
    {
     "line": 29,
     "text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
     "highlight": false
    }
   ]
  }
 ],
 "rejected": [],
 "steps": [
  {
   "order": 1,
   "key": "harbour_gate_code",
   "action": "Set harbour_gate_code to gate-4417.",
   "tier": "A",
   "dependencies": [],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "gate-4417"
  },
  {
   "order": 2,
   "key": "ferry_fuel_grade",
   "action": "Set ferry_fuel_grade to marine-diesel-b.",
   "tier": "A",
   "dependencies": [
    "harbour_gate_code"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "marine-diesel-b"
  },
  {
   "order": 3,
   "key": "ticket_refund_window",
   "action": "Set ticket_refund_window to 72h.",
   "tier": "A",
   "dependencies": [
    "ferry_fuel_grade"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "72h"
  },
  {
   "order": 4,
   "key": "dock_lighting_mode",
   "action": "Set dock_lighting_mode to amber-dim.",
   "tier": "A",
   "dependencies": [
    "ticket_refund_window"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "amber-dim"
  },
  {
   "order": 5,
   "key": "cargo_scan_rate",
   "action": "Set cargo_scan_rate to 180rpm.",
   "tier": "A",
   "dependencies": [
    "dock_lighting_mode"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "180rpm"
  },
  {
   "order": 6,
   "key": "crew_rest_hours",
   "action": "Set crew_rest_hours to 11h.",
   "tier": "A",
   "dependencies": [
    "cargo_scan_rate"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "11h"
  },
  {
   "order": 7,
   "key": "tide_sensor_interval",
   "action": "Set tide_sensor_interval to 90s.",
   "tier": "A",
   "dependencies": [
    "crew_rest_hours"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "90s"
  },
  {
   "order": 8,
   "key": "mooring_inspection_day",
   "action": "Set mooring_inspection_day to tuesday.",
   "tier": "A",
   "dependencies": [
    "tide_sensor_interval"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "tuesday"
  },
  {
   "order": 9,
   "key": "passenger_boarding_lead",
   "action": "Set passenger_boarding_lead to 45min.",
   "tier": "A",
   "dependencies": [
    "mooring_inspection_day"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "45min"
  },
  {
   "order": 10,
   "key": "warehouse_humidity_cap",
   "action": "Set warehouse_humidity_cap to 55pct.",
   "tier": "A",
   "dependencies": [
    "passenger_boarding_lead"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "55pct"
  },
  {
   "order": 11,
   "key": "radio_relay_power",
   "action": "Set radio_relay_power to 25w.",
   "tier": "A",
   "dependencies": [
    "warehouse_humidity_cap"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "25w"
  },
  {
   "order": 12,
   "key": "customs_lane_count",
   "action": "Set customs_lane_count to 5.",
   "tier": "A",
   "dependencies": [
    "radio_relay_power"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "5"
  },
  {
   "order": 13,
   "key": "fuel_barge_schedule",
   "action": "Set fuel_barge_schedule to nightly-0130.",
   "tier": "A",
   "dependencies": [
    "customs_lane_count"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "nightly-0130"
  },
  {
   "order": 14,
   "key": "lighthouse_beam_arc",
   "action": "Set lighthouse_beam_arc to 270deg.",
   "tier": "A",
   "dependencies": [
    "fuel_barge_schedule"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "270deg"
  },
  {
   "order": 15,
   "key": "ledger_audit_cadence",
   "action": "Set ledger_audit_cadence to fortnightly.",
   "tier": "A",
   "dependencies": [
    "lighthouse_beam_arc"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "fortnightly"
  },
  {
   "order": 16,
   "key": "water_pressure_target",
   "action": "Set water_pressure_target to 6bar.",
   "tier": "A",
   "dependencies": [
    "ledger_audit_cadence"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "6bar"
  },
  {
   "order": 17,
   "key": "crane_slew_limit",
   "action": "Set crane_slew_limit to 0.8rpm.",
   "tier": "A",
   "dependencies": [
    "water_pressure_target"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "0.8rpm"
  },
  {
   "order": 18,
   "key": "archive_box_size",
   "action": "Set archive_box_size to a3-deep.",
   "tier": "A",
   "dependencies": [
    "crane_slew_limit"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "a3-deep"
  },
  {
   "order": 19,
   "key": "oncall_escalation_delay",
   "action": "Set oncall_escalation_delay to 10min.",
   "tier": "A",
   "dependencies": [
    "archive_box_size"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "10min"
  },
  {
   "order": 20,
   "key": "gate_camera_retention",
   "action": "Set gate_camera_retention to 21d.",
   "tier": "A",
   "dependencies": [
    "oncall_escalation_delay"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "21d"
  },
  {
   "order": 21,
   "key": "ferry_crossing_speed",
   "action": "Set ferry_crossing_speed to 14kn.",
   "tier": "A",
   "dependencies": [
    "gate_camera_retention"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "14kn"
  },
  {
   "order": 22,
   "key": "ticket_kiosk_language",
   "action": "Set ticket_kiosk_language to id-en.",
   "tier": "A",
   "dependencies": [
    "ferry_crossing_speed"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "id-en"
  },
  {
   "order": 23,
   "key": "cargo_cold_chain_temp",
   "action": "Set cargo_cold_chain_temp to 4c.",
   "tier": "A",
   "dependencies": [
    "ticket_kiosk_language"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "4c"
  },
  {
   "order": 24,
   "key": "crew_muster_point",
   "action": "Set crew_muster_point to pier-north.",
   "tier": "A",
   "dependencies": [
    "cargo_cold_chain_temp"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "pier-north"
  },
  {
   "order": 25,
   "key": "weather_alert_radius",
   "action": "Set weather_alert_radius to 25km.",
   "tier": "A",
   "dependencies": [
    "crew_muster_point"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "25km"
  },
  {
   "order": 26,
   "key": "dock_fender_type",
   "action": "Set dock_fender_type to foam-filled.",
   "tier": "A",
   "dependencies": [
    "weather_alert_radius"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "foam-filled"
  },
  {
   "order": 27,
   "key": "signal_flag_set",
   "action": "Set signal_flag_set to ics-2026.",
   "tier": "A",
   "dependencies": [
    "dock_fender_type"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "ics-2026"
  },
  {
   "order": 28,
   "key": "provision_delivery_day",
   "action": "Set provision_delivery_day to wednesday.",
   "tier": "A",
   "dependencies": [
    "signal_flag_set"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "wednesday"
  },
  {
   "order": 29,
   "key": "inspection_drone_altitude",
   "action": "Set inspection_drone_altitude to 60m.",
   "tier": "A",
   "dependencies": [
    "provision_delivery_day"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "60m"
  },
  {
   "order": 30,
   "key": "postal_sort_cutoff",
   "action": "Set postal_sort_cutoff to 16:30.",
   "tier": "A",
   "dependencies": [
    "inspection_drone_altitude"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "16:30"
  },
  {
   "order": 31,
   "key": "harbour_depth_minimum",
   "action": "Set harbour_depth_minimum to 9.5m.",
   "tier": "A",
   "dependencies": [
    "postal_sort_cutoff"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "9.5m"
  },
  {
   "order": 32,
   "key": "engine_overhaul_interval",
   "action": "Set engine_overhaul_interval to 4000h.",
   "tier": "A",
   "dependencies": [
    "harbour_depth_minimum"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "4000h"
  },
  {
   "order": 33,
   "key": "passenger_wifi_quota",
   "action": "Set passenger_wifi_quota to 500mb.",
   "tier": "A",
   "dependencies": [
    "engine_overhaul_interval"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "500mb"
  },
  {
   "order": 34,
   "key": "mooring_bollard_rating",
   "action": "Set mooring_bollard_rating to 80t.",
   "tier": "A",
   "dependencies": [
    "passenger_wifi_quota"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "80t"
  },
  {
   "order": 35,
   "key": "customs_dog_shift",
   "action": "Set customs_dog_shift to 06-14.",
   "tier": "A",
   "dependencies": [
    "mooring_bollard_rating"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "06-14"
  },
  {
   "order": 36,
   "key": "fuel_sample_retention",
   "action": "Set fuel_sample_retention to 180d.",
   "tier": "A",
   "dependencies": [
    "customs_dog_shift"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "180d"
  },
  {
   "order": 37,
   "key": "ticket_price_tier",
   "action": "Set ticket_price_tier to tier-3.",
   "tier": "A",
   "dependencies": [
    "fuel_sample_retention"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "tier-3"
  },
  {
   "order": 38,
   "key": "crew_training_cycle",
   "action": "Set crew_training_cycle to 6mo.",
   "tier": "A",
   "dependencies": [
    "ticket_price_tier"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "6mo"
  },
  {
   "order": 39,
   "key": "warehouse_ventilation_rate",
   "action": "Set warehouse_ventilation_rate to 12ach.",
   "tier": "A",
   "dependencies": [
    "crew_training_cycle"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "12ach"
  },
  {
   "order": 40,
   "key": "night_navigation_lights",
   "action": "Set night_navigation_lights to led-360.",
   "tier": "A",
   "dependencies": [
    "warehouse_ventilation_rate"
   ],
   "consensus": true,
   "reviewer_verdict": "confirm",
   "applied": true,
   "value": "led-360"
  }
 ],
 "executor_diff": [
  {
   "key": "harbour_gate_code",
   "before": null,
   "after": "gate-4417"
  },
  {
   "key": "ferry_fuel_grade",
   "before": null,
   "after": "marine-diesel-b"
  },
  {
   "key": "ticket_refund_window",
   "before": null,
   "after": "72h"
  },
  {
   "key": "dock_lighting_mode",
   "before": null,
   "after": "amber-dim"
  },
  {
   "key": "cargo_scan_rate",
   "before": null,
   "after": "180rpm"
  },
  {
   "key": "crew_rest_hours",
   "before": null,
   "after": "11h"
  },
  {
   "key": "tide_sensor_interval",
   "before": null,
   "after": "90s"
  },
  {
   "key": "mooring_inspection_day",
   "before": null,
   "after": "tuesday"
  },
  {
   "key": "passenger_boarding_lead",
   "before": null,
   "after": "45min"
  },
  {
   "key": "warehouse_humidity_cap",
   "before": null,
   "after": "55pct"
  },
  {
   "key": "radio_relay_power",
   "before": null,
   "after": "25w"
  },
  {
   "key": "customs_lane_count",
   "before": null,
   "after": "5"
  },
  {
   "key": "fuel_barge_schedule",
   "before": null,
   "after": "nightly-0130"
  },
  {
   "key": "lighthouse_beam_arc",
   "before": null,
   "after": "270deg"
  },
  {
   "key": "ledger_audit_cadence",
   "before": null,
   "after": "fortnightly"
  },
  {
   "key": "water_pressure_target",
   "before": null,
   "after": "6bar"
  },
  {
   "key": "crane_slew_limit",
   "before": null,
   "after": "0.8rpm"
  },
  {
   "key": "archive_box_size",
   "before": null,
   "after": "a3-deep"
  },
  {
   "key": "oncall_escalation_delay",
   "before": null,
   "after": "10min"
  },
  {
   "key": "gate_camera_retention",
   "before": null,
   "after": "21d"
  },
  {
   "key": "ferry_crossing_speed",
   "before": null,
   "after": "14kn"
  },
  {
   "key": "ticket_kiosk_language",
   "before": null,
   "after": "id-en"
  },
  {
   "key": "cargo_cold_chain_temp",
   "before": null,
   "after": "4c"
  },
  {
   "key": "crew_muster_point",
   "before": null,
   "after": "pier-north"
  },
  {
   "key": "weather_alert_radius",
   "before": null,
   "after": "25km"
  },
  {
   "key": "dock_fender_type",
   "before": null,
   "after": "foam-filled"
  },
  {
   "key": "signal_flag_set",
   "before": null,
   "after": "ics-2026"
  },
  {
   "key": "provision_delivery_day",
   "before": null,
   "after": "wednesday"
  },
  {
   "key": "inspection_drone_altitude",
   "before": null,
   "after": "60m"
  },
  {
   "key": "postal_sort_cutoff",
   "before": null,
   "after": "16:30"
  },
  {
   "key": "harbour_depth_minimum",
   "before": null,
   "after": "9.5m"
  },
  {
   "key": "engine_overhaul_interval",
   "before": null,
   "after": "4000h"
  },
  {
   "key": "passenger_wifi_quota",
   "before": null,
   "after": "500mb"
  },
  {
   "key": "mooring_bollard_rating",
   "before": null,
   "after": "80t"
  },
  {
   "key": "customs_dog_shift",
   "before": null,
   "after": "06-14"
  },
  {
   "key": "fuel_sample_retention",
   "before": null,
   "after": "180d"
  },
  {
   "key": "ticket_price_tier",
   "before": null,
   "after": "tier-3"
  },
  {
   "key": "crew_training_cycle",
   "before": null,
   "after": "6mo"
  },
  {
   "key": "warehouse_ventilation_rate",
   "before": null,
   "after": "12ach"
  },
  {
   "key": "night_navigation_lights",
   "before": null,
   "after": "led-360"
  }
 ],
 "total_tokens": 3619221
};
