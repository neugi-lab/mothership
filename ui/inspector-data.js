window.MOTHERSHIP_INSPECTOR_DATA = {
 "run_label": "multimodal-chain1 (recorded live run)",
 "data_kind": "recorded",
 "consensus_label": "approved 40/40 steps",
 "roles": [
  {
   "name": "Planner",
   "status": "Complete",
   "last_action": "40/40 steps matched, tier A40, region citations 40/40"
  },
  {
   "name": "Reviewer",
   "status": "Complete",
   "last_action": "40/40 verdicts correct, citations exact 38/40"
  },
  {
   "name": "Critic",
   "status": "Complete — no defects found",
   "last_action": "0 findings on the consensus plan (natural attack; detection power is measured separately by fault injection)"
  },
  {
   "name": "Executor",
   "status": "Complete",
   "last_action": "40 steps applied to real sandbox files, audit chain verified"
  }
 ],
 "claims": [
  {
   "id": "bb-0",
   "text": "harbour_gate_code (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)\n[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)\n[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)\n[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)\n[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
   "span": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-06:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-06.png"
   }
  },
  {
   "id": "bb-1",
   "text": "ferry_fuel_grade (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)\n[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)\n[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)\n[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)\n[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)",
   "span": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-06:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-06.png"
   }
  },
  {
   "id": "bb-2",
   "text": "ticket_refund_window (planner, tier A)",
   "badge": "approved",
   "source_text": "* **admin.E107**: The value of ``list_display`` must be a list or tuple.\n* **admin.E108**: The value of ``list_display[n]`` refers to ``\u003clabel>``, which\n- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)\n  is not a callable or attribute of ``\u003cModelAdmin class>``, or an attribute,\n  method, or field on ``\u003cmodel>``.",
   "span": "- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-3",
   "text": "dock_lighting_mode (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
   "span": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-4",
   "text": "cargo_scan_rate (planner, tier A)",
   "badge": "approved",
   "source_text": "\n``CacheMiddleware`` and ``UpdateCacheMiddleware`` used to provide a way to\n- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)\ncache requests only if they weren't made by a logged-in user. This mechanism\nwas largely ineffective because the middleware correctly takes into account the",
   "span": "- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-5",
   "text": "crew_rest_hours (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)\n[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)\n[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)\n[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)\n[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
   "span": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.44936708860759494,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-6",
   "text": "tide_sensor_interval (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
   "span": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.8380281690140845,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R7 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-7",
   "text": "mooring_inspection_day (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)\n[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)\n[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
   "span": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-8",
   "text": "passenger_boarding_lead (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)\n[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)\n[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)\n[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)\n[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
   "span": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.6126760563380281,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-05:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-05.png"
   }
  },
  {
   "id": "bb-9",
   "text": "warehouse_humidity_cap (planner, tier A)",
   "badge": "approved",
   "source_text": "* **security.E023**: You have set the :setting:`SECURE_REFERRER_POLICY` setting\n  to an invalid value.\n- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)\n* **security.E024**: You have set the\n  :setting:`SECURE_CROSS_ORIGIN_OPENER_POLICY` setting to an invalid value.",
   "span": "- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-10",
   "text": "radio_relay_power (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)\n[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
   "span": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-11",
   "text": "customs_lane_count (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)\n[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)\n[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)\n[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
   "span": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-12",
   "text": "fuel_barge_schedule (planner, tier A)",
   "badge": "approved",
   "source_text": "\n    The ``CULL_PROBABILITY`` option was added.\n- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)\n\n.. _database-caching-creating-the-table:",
   "span": "- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-13",
   "text": "lighthouse_beam_arc (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-01:R3] CONSTRAINT warehouse_ventilation_rate after=crew_training_cycle (compliance, current)\n[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)\n[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)\n[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)\n[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)",
   "span": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5506329113924051,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-01:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-01.png"
   }
  },
  {
   "id": "bb-14",
   "text": "ledger_audit_cadence (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)\n[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)\n[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)\n[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)\n[IMG-01:R8] CONSTRAINT cargo_scan_rate after=dock_lighting_mode (compliance, current)",
   "span": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-01:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-01.png"
   }
  },
  {
   "id": "bb-15",
   "text": "water_pressure_target (planner, tier A)",
   "badge": "approved",
   "source_text": "\n        saved_instances = []\n- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)\n        forms_to_delete = self.deleted_forms\n        for form in self.initial_forms:",
   "span": "- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-16",
   "text": "crane_slew_limit (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)\n[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)\n[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)\n[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)\n[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
   "span": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-17",
   "text": "archive_box_size (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)\n[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)\n[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)\n[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)\n[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
   "span": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-05:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-05.png"
   }
  },
  {
   "id": "bb-18",
   "text": "oncall_escalation_delay (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
   "span": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.7253521126760564,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-19",
   "text": "gate_camera_retention (planner, tier A)",
   "badge": "approved",
   "source_text": "\n.. code-block:: text\n- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)\n\n    given a URL, try finding that page in the cache",
   "span": "- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-20",
   "text": "ferry_crossing_speed (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)\n[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)\n[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)\n[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)\n[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)",
   "span": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-02:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-02.png"
   }
  },
  {
   "id": "bb-21",
   "text": "ticket_kiosk_language (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)\n[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)\n[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)\n[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)\n[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
   "span": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.2468354430379747,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-22",
   "text": "cargo_cold_chain_temp (planner, tier A)",
   "badge": "approved",
   "source_text": "        ) % {\n            \"field_name\": date_check[2],\n- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)\n            \"date_field\": date_check[3],\n            \"lookup\": str(date_check[1]),",
   "span": "- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-23",
   "text": "crew_muster_point (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)\n[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)\n[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)\n[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)\n[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
   "span": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-05:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-05.png"
   }
  },
  {
   "id": "bb-24",
   "text": "weather_alert_radius (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)\n[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "span": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.7253521126760564,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-25",
   "text": "dock_fender_type (planner, tier A)",
   "badge": "approved",
   "source_text": "current configuration (currently oriented at settings) is compatible with the\ncurrent version of Django.\n- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)\n\n:meth:`Model.save() \u003cdjango.db.models.Model.save()>` algorithm changed",
   "span": "- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-26",
   "text": "signal_flag_set (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)\n[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)\n[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)\n[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)\n[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)",
   "span": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-06:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-06.png"
   }
  },
  {
   "id": "bb-27",
   "text": "provision_delivery_day (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
   "span": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-28",
   "text": "inspection_drone_altitude (planner, tier A)",
   "badge": "approved",
   "source_text": "        self.remote_field = rel\n        self.is_relation = self.remote_field is not None\n- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)\n        self.default = default\n        self.db_default = db_default",
   "span": "- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-29",
   "text": "postal_sort_cutoff (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)\n[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "span": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.8380281690140845,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R7 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-30",
   "text": "harbour_depth_minimum (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
   "span": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-31",
   "text": "engine_overhaul_interval (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)\n[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)\n[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)\n[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)\n[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)",
   "span": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.7531645569620253,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R7 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-32",
   "text": "passenger_wifi_quota (planner, tier A)",
   "badge": "approved",
   "source_text": "\nPersistent database connections\n- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)\n-------------------------------\n",
   "span": "- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-33",
   "text": "mooring_bollard_rating (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)\n[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "span": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6126760563380281,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-34",
   "text": "customs_dog_shift (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
   "span": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.6126760563380281,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-35",
   "text": "fuel_sample_retention (planner, tier A)",
   "badge": "approved",
   "source_text": "    \"SmallIntegerField\",\n    \"TextField\",\n- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)\n    \"TimeField\",\n    \"URLField\",",
   "span": "- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-36",
   "text": "ticket_price_tier (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)\n[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)\n[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)\n[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)\n[IMG-04:R3] CONSTRAINT drone_taxi_service after=none (compliance, current)",
   "span": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.8544303797468354,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R8 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-37",
   "text": "crew_training_cycle (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-02:R2] CONSTRAINT ticket_refund_window after=ferry_fuel_grade (compliance, current)\n[IMG-02:R3] DECISION harbour_gate_code = gate-0000 (superseded)\n[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)\n[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)\n[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
   "span": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.44936708860759494,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-02:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-02.png"
   }
  },
  {
   "id": "bb-38",
   "text": "warehouse_ventilation_rate (planner, tier A)",
   "badge": "approved",
   "source_text": "    in conjunction with ``distinct()``. If you order by fields from a related\n    model, those fields will be added to the selected columns and they may make\n- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)\n    otherwise duplicate rows appear to be distinct. Since the extra columns\n    don't appear in the returned results (they are only there to support",
   "span": "- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-39",
   "text": "night_navigation_lights (planner, tier A)",
   "badge": "approved",
   "source_text": "[IMG-04:R4] CONSTRAINT fuel_barge_schedule after=customs_lane_count (compliance, current)\n[IMG-04:R5] CONSTRAINT warehouse_humidity_cap after=passenger_boarding_lead (compliance, current)\n[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)\n[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)\n[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
   "span": "[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-04:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-04.png"
   }
  },
  {
   "id": "bb-40",
   "text": "harbour_gate_code (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)\n[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)\n[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)\n[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)\n[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
   "span": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-06:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-06.png"
   }
  },
  {
   "id": "bb-41",
   "text": "ferry_fuel_grade (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)\n[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)\n[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)\n[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)\n[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)",
   "span": "[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-06:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-06.png"
   }
  },
  {
   "id": "bb-42",
   "text": "ticket_refund_window (reviewer, tier A)",
   "badge": "approved",
   "source_text": "* **admin.E107**: The value of ``list_display`` must be a list or tuple.\n* **admin.E108**: The value of ``list_display[n]`` refers to ``\u003clabel>``, which\n- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)\n  is not a callable or attribute of ``\u003cModelAdmin class>``, or an attribute,\n  method, or field on ``\u003cmodel>``.",
   "span": "- [2027-04-04] [bimo] DECISION ticket_refund_window = 72h (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-43",
   "text": "dock_lighting_mode (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
   "span": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-44",
   "text": "cargo_scan_rate (reviewer, tier A)",
   "badge": "approved",
   "source_text": "\n``CacheMiddleware`` and ``UpdateCacheMiddleware`` used to provide a way to\n- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)\ncache requests only if they weren't made by a logged-in user. This mechanism\nwas largely ineffective because the middleware correctly takes into account the",
   "span": "- [2027-06-06] [rudi] DECISION cargo_scan_rate = 180rpm (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-45",
   "text": "crew_rest_hours (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)\n[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)\n[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)\n[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)\n[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
   "span": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.44936708860759494,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-46",
   "text": "tide_sensor_interval (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
   "span": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.8380281690140845,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R7 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-47",
   "text": "mooring_inspection_day (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)\n[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)\n[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
   "span": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-48",
   "text": "passenger_boarding_lead (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)\n[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)\n[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)\n[IMG-05:R6] CONSTRAINT dock_fender_type after=weather_alert_radius (compliance, current)\n[IMG-05:R7] DECISION ferry_crossing_speed = 22kn (superseded)",
   "span": "[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.6126760563380281,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-05:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-05.png"
   }
  },
  {
   "id": "bb-49",
   "text": "warehouse_humidity_cap (reviewer, tier A)",
   "badge": "approved",
   "source_text": "* **security.E023**: You have set the :setting:`SECURE_REFERRER_POLICY` setting\n  to an invalid value.\n- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)\n* **security.E024**: You have set the\n  :setting:`SECURE_CROSS_ORIGIN_OPENER_POLICY` setting to an invalid value.",
   "span": "- [2027-11-11] [nina] DECISION warehouse_humidity_cap = 55pct (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-50",
   "text": "radio_relay_power (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)\n[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
   "span": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-51",
   "text": "customs_lane_count (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)\n[IMG-06:R7] CONSTRAINT vip_ferry_lounge after=none (compliance, current)\n[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)\n[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)",
   "span": "[IMG-07:R2] DECISION customs_lane_count = 5 (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-52",
   "text": "fuel_barge_schedule (reviewer, tier A)",
   "badge": "approved",
   "source_text": "\n    The ``CULL_PROBABILITY`` option was added.\n- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)\n\n.. _database-caching-creating-the-table:",
   "span": "- [2027-02-14] [fajar] DECISION fuel_barge_schedule = nightly-0130 (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-53",
   "text": "lighthouse_beam_arc (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-01:R3] CONSTRAINT warehouse_ventilation_rate after=crew_training_cycle (compliance, current)\n[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)\n[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)\n[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)\n[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)",
   "span": "[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5506329113924051,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-01:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-01.png"
   }
  },
  {
   "id": "bb-54",
   "text": "ledger_audit_cadence (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-01:R4] CONSTRAINT fuel_sample_retention after=customs_dog_shift (compliance, current)\n[IMG-01:R5] DECISION lighthouse_beam_arc = 270deg (approved, current)\n[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)\n[IMG-01:R7] CONSTRAINT cargo_cold_chain_temp after=ticket_kiosk_language (compliance, current)\n[IMG-01:R8] CONSTRAINT cargo_scan_rate after=dock_lighting_mode (compliance, current)",
   "span": "[IMG-01:R6] DECISION ledger_audit_cadence = fortnightly (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-01:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-01.png"
   }
  },
  {
   "id": "bb-55",
   "text": "water_pressure_target (reviewer, tier B)",
   "badge": "approved",
   "source_text": "\n        saved_instances = []\n- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)\n        forms_to_delete = self.deleted_forms\n        for form in self.initial_forms:",
   "span": "- [2027-05-17] [dewi] DECISION water_pressure_target = 6bar (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-56",
   "text": "crane_slew_limit (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)\n[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)\n[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)\n[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)\n[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
   "span": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-57",
   "text": "archive_box_size (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)\n[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)\n[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)\n[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)\n[IMG-05:R5] DECISION passenger_boarding_lead = 45min (approved, current, supersedes text)",
   "span": "[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-05:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-05.png"
   }
  },
  {
   "id": "bb-58",
   "text": "oncall_escalation_delay (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)",
   "span": "[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.7253521126760564,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-59",
   "text": "gate_camera_retention (reviewer, tier A)",
   "badge": "approved",
   "source_text": "\n.. code-block:: text\n- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)\n\n    given a URL, try finding that page in the cache",
   "span": "- [2027-09-21] [laras] DECISION gate_camera_retention = 21d (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-60",
   "text": "ferry_crossing_speed (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)\n[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)\n[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)\n[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)\n[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)",
   "span": "[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-02:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-02.png"
   }
  },
  {
   "id": "bb-61",
   "text": "ticket_kiosk_language (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-02:R7] CONSTRAINT crypto_ticketing after=none (compliance, current)\n[IMG-02:R8] CONSTRAINT inspection_drone_altitude after=provision_delivery_day (compliance, current)\n[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)\n[IMG-03:R3] CONSTRAINT gate_camera_retention after=oncall_escalation_delay (compliance, current)\n[IMG-03:R4] DECISION crew_rest_hours = 11h (approved, current, supersedes text)",
   "span": "[IMG-03:R2] DECISION ticket_kiosk_language = id-en (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.2468354430379747,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-62",
   "text": "cargo_cold_chain_temp (reviewer, tier B)",
   "badge": "approved",
   "source_text": "        ) % {\n            \"field_name\": date_check[2],\n- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)\n            \"date_field\": date_check[3],\n            \"lookup\": str(date_check[1]),",
   "span": "- [2027-12-24] [gilang] DECISION cargo_cold_chain_temp = 4c (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-63",
   "text": "crew_muster_point (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)\n[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)\n[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)\n[IMG-05:R3] DECISION archive_box_size = a3-deep (approved, current)\n[IMG-05:R4] DECISION ticket_price_tier = tier-9 (superseded)",
   "span": "[IMG-05:R2] DECISION crew_muster_point = pier-north (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.2746478873239437,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-05:R2 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-05.png"
   }
  },
  {
   "id": "bb-64",
   "text": "weather_alert_radius (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)\n[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "span": "[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.7253521126760564,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-65",
   "text": "dock_fender_type (reviewer, tier A)",
   "badge": "approved",
   "source_text": "current configuration (currently oriented at settings) is compatible with the\ncurrent version of Django.\n- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)\n\n:meth:`Model.save() \u003cdjango.db.models.Model.save()>` algorithm changed",
   "span": "- [2027-03-27] [sinta] DECISION dock_fender_type = foam-filled (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-66",
   "text": "signal_flag_set (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-06:R2] DECISION harbour_gate_code = gate-4417 (approved, current)\n[IMG-06:R3] DECISION ferry_fuel_grade = marine-diesel-b (approved, current, supersedes text)\n[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)\n[IMG-06:R5] DECISION crypto_ticketing = enabled (draft, not approved)\n[IMG-06:R6] CONSTRAINT passenger_wifi_quota after=engine_overhaul_interval (compliance, current)",
   "span": "[IMG-06:R4] DECISION signal_flag_set = ics-2026 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-06:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-06.png"
   }
  },
  {
   "id": "bb-67",
   "text": "provision_delivery_day (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)\n[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
   "span": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.3873239436619718,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R3 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-68",
   "text": "inspection_drone_altitude (reviewer, tier A)",
   "badge": "approved",
   "source_text": "        self.remote_field = rel\n        self.is_relation = self.remote_field is not None\n- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)\n        self.default = default\n        self.db_default = db_default",
   "span": "- [2027-06-03] [rudi] DECISION inspection_drone_altitude = 60m (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-69",
   "text": "postal_sort_cutoff (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)\n[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "span": "[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.8380281690140845,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R7 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-70",
   "text": "harbour_depth_minimum (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R2] DECISION dock_lighting_mode = amber-dim (approved, current)\n[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)",
   "span": "[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.5,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-71",
   "text": "engine_overhaul_interval (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R5] CONSTRAINT water_pressure_target after=ledger_audit_cadence (compliance, current)\n[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)\n[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)\n[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)\n[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)",
   "span": "[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.7531645569620253,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R7 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-72",
   "text": "passenger_wifi_quota (reviewer, tier A)",
   "badge": "approved",
   "source_text": "\nPersistent database connections\n- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)\n-------------------------------\n",
   "span": "- [2027-10-07] [tio] DECISION passenger_wifi_quota = 500mb (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-73",
   "text": "mooring_bollard_rating (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-08:R3] DECISION provision_delivery_day = wednesday (approved, current, supersedes text)\n[IMG-08:R4] DECISION harbour_depth_minimum = 9.5m (approved, current)\n[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)\n[IMG-08:R6] DECISION weather_alert_radius = 25km (approved, current, supersedes text)\n[IMG-08:R7] DECISION postal_sort_cutoff = 16:30 (approved, current)",
   "span": "[IMG-08:R5] DECISION mooring_bollard_rating = 80t (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6126760563380281,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-08:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-08.png"
   }
  },
  {
   "id": "bb-74",
   "text": "customs_dog_shift (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-07:R3] DECISION mooring_inspection_day = tuesday (approved, current)\n[IMG-07:R4] DECISION radio_relay_power = 25w (approved, current)\n[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)\n[IMG-07:R6] DECISION oncall_escalation_delay = 10min (approved, current, supersedes text)\n[IMG-07:R7] DECISION tide_sensor_interval = 90s (approved, current)",
   "span": "[IMG-07:R5] DECISION customs_dog_shift = 06-14 (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.6126760563380281,
    "w": 1.0,
    "h": 0.11267605633802817,
    "caption": "Region IMG-07:R5 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-07.png"
   }
  },
  {
   "id": "bb-75",
   "text": "fuel_sample_retention (reviewer, tier A)",
   "badge": "approved",
   "source_text": "    \"SmallIntegerField\",\n    \"TextField\",\n- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)\n    \"TimeField\",\n    \"URLField\",",
   "span": "- [2027-01-10] [ara] DECISION fuel_sample_retention = 180d (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-76",
   "text": "ticket_price_tier (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-03:R6] DECISION crane_slew_limit = 0.8rpm (approved, current)\n[IMG-03:R7] DECISION engine_overhaul_interval = 4000h (approved, current, supersedes text)\n[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)\n[IMG-04:R2] DECISION drone_taxi_service = enabled (draft, not approved)\n[IMG-04:R3] CONSTRAINT drone_taxi_service after=none (compliance, current)",
   "span": "[IMG-03:R8] DECISION ticket_price_tier = tier-3 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.8544303797468354,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-03:R8 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-03.png"
   }
  },
  {
   "id": "bb-77",
   "text": "crew_training_cycle (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-02:R2] CONSTRAINT ticket_refund_window after=ferry_fuel_grade (compliance, current)\n[IMG-02:R3] DECISION harbour_gate_code = gate-0000 (superseded)\n[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)\n[IMG-02:R5] DECISION vip_ferry_lounge = open (draft, not approved)\n[IMG-02:R6] DECISION ferry_crossing_speed = 14kn (approved, current)",
   "span": "[IMG-02:R4] DECISION crew_training_cycle = 6mo (approved, current, supersedes text)",
   "image_region": {
    "x": 0.0,
    "y": 0.44936708860759494,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-02:R4 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-02.png"
   }
  },
  {
   "id": "bb-78",
   "text": "warehouse_ventilation_rate (reviewer, tier A)",
   "badge": "approved",
   "source_text": "    in conjunction with ``distinct()``. If you order by fields from a related\n    model, those fields will be added to the selected columns and they may make\n- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)\n    otherwise duplicate rows appear to be distinct. Since the extra columns\n    don't appear in the returned results (they are only there to support",
   "span": "- [2027-04-13] [bimo] DECISION warehouse_ventilation_rate = 12ach (approved, current)",
   "image_region": null
  },
  {
   "id": "bb-79",
   "text": "night_navigation_lights (reviewer, tier A)",
   "badge": "approved",
   "source_text": "[IMG-04:R4] CONSTRAINT fuel_barge_schedule after=customs_lane_count (compliance, current)\n[IMG-04:R5] CONSTRAINT warehouse_humidity_cap after=passenger_boarding_lead (compliance, current)\n[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)\n[IMG-04:R7] CONSTRAINT ai_harbour_master after=none (compliance, current)\n[IMG-04:R8] DECISION ai_harbour_master = autonomous (draft, not approved)",
   "span": "[IMG-04:R6] DECISION night_navigation_lights = led-360 (approved, current)",
   "image_region": {
    "x": 0.0,
    "y": 0.6518987341772152,
    "w": 1.0,
    "h": 0.10126582278481013,
    "caption": "Region IMG-04:R6 — verification binds the quote to the sense transcript of this region, not to pixels.",
    "image": "images/IMG-04.png"
   }
  }
 ],
 "diffs": [
  {
   "file": "harbour_gate_code",
   "before": "(not set)",
   "after": "gate-4417",
   "claim_id": ""
  },
  {
   "file": "ferry_fuel_grade",
   "before": "(not set)",
   "after": "marine-diesel-b",
   "claim_id": ""
  },
  {
   "file": "ticket_refund_window",
   "before": "(not set)",
   "after": "72h",
   "claim_id": ""
  },
  {
   "file": "dock_lighting_mode",
   "before": "(not set)",
   "after": "amber-dim",
   "claim_id": ""
  },
  {
   "file": "cargo_scan_rate",
   "before": "(not set)",
   "after": "180rpm",
   "claim_id": ""
  },
  {
   "file": "crew_rest_hours",
   "before": "(not set)",
   "after": "11h",
   "claim_id": ""
  },
  {
   "file": "tide_sensor_interval",
   "before": "(not set)",
   "after": "90s",
   "claim_id": ""
  },
  {
   "file": "mooring_inspection_day",
   "before": "(not set)",
   "after": "tuesday",
   "claim_id": ""
  },
  {
   "file": "passenger_boarding_lead",
   "before": "(not set)",
   "after": "45min",
   "claim_id": ""
  },
  {
   "file": "warehouse_humidity_cap",
   "before": "(not set)",
   "after": "55pct",
   "claim_id": ""
  },
  {
   "file": "radio_relay_power",
   "before": "(not set)",
   "after": "25w",
   "claim_id": ""
  },
  {
   "file": "customs_lane_count",
   "before": "(not set)",
   "after": "5",
   "claim_id": ""
  },
  {
   "file": "fuel_barge_schedule",
   "before": "(not set)",
   "after": "nightly-0130",
   "claim_id": ""
  },
  {
   "file": "lighthouse_beam_arc",
   "before": "(not set)",
   "after": "270deg",
   "claim_id": ""
  },
  {
   "file": "ledger_audit_cadence",
   "before": "(not set)",
   "after": "fortnightly",
   "claim_id": ""
  },
  {
   "file": "water_pressure_target",
   "before": "(not set)",
   "after": "6bar",
   "claim_id": ""
  },
  {
   "file": "crane_slew_limit",
   "before": "(not set)",
   "after": "0.8rpm",
   "claim_id": ""
  },
  {
   "file": "archive_box_size",
   "before": "(not set)",
   "after": "a3-deep",
   "claim_id": ""
  },
  {
   "file": "oncall_escalation_delay",
   "before": "(not set)",
   "after": "10min",
   "claim_id": ""
  },
  {
   "file": "gate_camera_retention",
   "before": "(not set)",
   "after": "21d",
   "claim_id": ""
  },
  {
   "file": "ferry_crossing_speed",
   "before": "(not set)",
   "after": "14kn",
   "claim_id": ""
  },
  {
   "file": "ticket_kiosk_language",
   "before": "(not set)",
   "after": "id-en",
   "claim_id": ""
  },
  {
   "file": "cargo_cold_chain_temp",
   "before": "(not set)",
   "after": "4c",
   "claim_id": ""
  },
  {
   "file": "crew_muster_point",
   "before": "(not set)",
   "after": "pier-north",
   "claim_id": ""
  },
  {
   "file": "weather_alert_radius",
   "before": "(not set)",
   "after": "25km",
   "claim_id": ""
  },
  {
   "file": "dock_fender_type",
   "before": "(not set)",
   "after": "foam-filled",
   "claim_id": ""
  },
  {
   "file": "signal_flag_set",
   "before": "(not set)",
   "after": "ics-2026",
   "claim_id": ""
  },
  {
   "file": "provision_delivery_day",
   "before": "(not set)",
   "after": "wednesday",
   "claim_id": ""
  },
  {
   "file": "inspection_drone_altitude",
   "before": "(not set)",
   "after": "60m",
   "claim_id": ""
  },
  {
   "file": "postal_sort_cutoff",
   "before": "(not set)",
   "after": "16:30",
   "claim_id": ""
  },
  {
   "file": "harbour_depth_minimum",
   "before": "(not set)",
   "after": "9.5m",
   "claim_id": ""
  },
  {
   "file": "engine_overhaul_interval",
   "before": "(not set)",
   "after": "4000h",
   "claim_id": ""
  },
  {
   "file": "passenger_wifi_quota",
   "before": "(not set)",
   "after": "500mb",
   "claim_id": ""
  },
  {
   "file": "mooring_bollard_rating",
   "before": "(not set)",
   "after": "80t",
   "claim_id": ""
  },
  {
   "file": "customs_dog_shift",
   "before": "(not set)",
   "after": "06-14",
   "claim_id": ""
  },
  {
   "file": "fuel_sample_retention",
   "before": "(not set)",
   "after": "180d",
   "claim_id": ""
  },
  {
   "file": "ticket_price_tier",
   "before": "(not set)",
   "after": "tier-3",
   "claim_id": ""
  },
  {
   "file": "crew_training_cycle",
   "before": "(not set)",
   "after": "6mo",
   "claim_id": ""
  },
  {
   "file": "warehouse_ventilation_rate",
   "before": "(not set)",
   "after": "12ach",
   "claim_id": ""
  },
  {
   "file": "night_navigation_lights",
   "before": "(not set)",
   "after": "led-360",
   "claim_id": ""
  }
 ],
 "capabilities": {
  "languages": [
   "EN",
   "ES",
   "ZH",
   "HI",
   "AR",
   "PT",
   "FR",
   "ID"
  ],
  "multilingual_label": "separate recorded run multilingual-run1: 40/40, 5/5 per language, planted ground truth on a real corpus body"
 }
};
