"""In-VM resilience: resume after process crash or VM reboot.

Honest boundary first: code inside a VM cannot resurrect the VM, and
nothing inside can resurrect a dead host. That takes an external
supervisor (host watchdog, cloud auto-restart, another machine
watching a heartbeat). What this module implements is everything
feasible *inside*:

- boot detection: the kernel boot id + uptime distinguish "process
  restarted" from "VM rebooted" from "heartbeat stale, host unknown";
- persistent task queue resume: jobs that were running when the
  process/VM died return to queued (attempts preserved, capped by
  the handoff rules) instead of vanishing or restarting from zero;
- state checkpoint/resume: a small JSON state file written atomically,
  so a resumed process continues where it left off;
- outward heartbeat file an external supervisor can watch;
- example systemd units (service auto-restart + timer) for the host
  to install — examples only, this code installs nothing.

See RESILIENCE.md for the full design and its limits.
"""
import json
import pathlib
import time

from .handoff import HandoffQueue

SYSTEMD_SERVICE = """[Unit]
Description=NeuGI MotherShip worker
After=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 -m mothership_trust.worker
Restart=on-failure
RestartSec=10
# A crash loop must surface, not spin forever:
StartLimitBurst=5
StartLimitIntervalSec=600

[Install]
WantedBy=multi-user.target
"""

SYSTEMD_TIMER = """[Unit]
Description=NeuGI MotherShip heartbeat check

[Timer]
OnBootSec=2min
OnUnitActiveSec=30min
Persistent=true

[Install]
WantedBy=timers.target
"""


def kernel_boot_id():
    path = pathlib.Path("/proc/sys/kernel/random/boot_id")
    return path.read_text().strip() if path.exists() else None


def uptime_seconds():
    path = pathlib.Path("/proc/uptime")
    if path.exists():
        return float(path.read_text().split()[0])
    return None


class Resilience:
    def __init__(self, home, boot_id=None, trusted_registry=None,
                 allow_unpinned_sources=False):
        self.home = pathlib.Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.boot_id = boot_id if boot_id is not None else kernel_boot_id()
        self.state_path = self.home / "resilience-state.json"
        self.heartbeat_path = self.home / "heartbeat.json"
        self.queue = HandoffQueue(
            self.home / "jobs.json",
            trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources)

    # -- state checkpoint / resume --------------------------------------
    def save_state(self, state):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"boot_id": self.boot_id, "saved_at": time.time(),
             "state": state}, indent=1))
        tmp.replace(self.state_path)

    def load_state(self):
        if not self.state_path.exists():
            return None
        return json.loads(self.state_path.read_text())

    # -- outward heartbeat ----------------------------------------------
    def beat(self, ts=None):
        record = {"boot_id": self.boot_id,
                  "ts": ts if ts is not None else time.time(),
                  "uptime_seconds": uptime_seconds()}
        self.heartbeat_path.write_text(json.dumps(record))
        return record

    # -- classification ---------------------------------------------------
    def classify_restart(self, stale_after=900, ts=None):
        """process_restart | vm_reboot | first_boot | unknown_stale.

        A changed kernel boot id proves the VM rebooted. Same boot id
        with prior state means only the process died. No prior state
        is a first boot. A heartbeat older than ``stale_after`` with
        no boot-id evidence is unknown — possibly a dead host, which
        only an external supervisor can act on."""
        prior = self.load_state()
        if prior is None:
            return {"kind": "first_boot"}
        if self.boot_id and prior.get("boot_id") \
                and self.boot_id != prior["boot_id"]:
            return {"kind": "vm_reboot",
                    "previous_boot_id": prior["boot_id"]}
        now = ts if ts is not None else time.time()
        if now - prior.get("saved_at", now) > stale_after \
                and not self.boot_id:
            return {"kind": "unknown_stale",
                    "detail": "no boot-id evidence and state is stale; "
                              "host death cannot be ruled out from "
                              "inside the VM"}
        return {"kind": "process_restart"}

    # -- queue resume ------------------------------------------------------
    def resume_queue(self):
        """Running jobs at death return to queued; done/failed stay."""
        resumed = []
        for job in self.queue.list(status="running"):
            job.update(status="queued", worker=None)
            self.queue.store.put(job, "handoff_resumed_after_restart")
            resumed.append(job["id"])
        return resumed

    def write_systemd_examples(self, dest):
        dest = pathlib.Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "neugi-mothership.service").write_text(SYSTEMD_SERVICE)
        (dest / "neugi-mothership-heartbeat.timer").write_text(SYSTEMD_TIMER)
        return [str(dest / "neugi-mothership.service"),
                str(dest / "neugi-mothership-heartbeat.timer")]
