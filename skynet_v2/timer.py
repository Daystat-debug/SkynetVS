"""HWA adapter. The mutation port and the read-only witness are separate dependencies."""
from dataclasses import dataclass
from typing import Protocol

from modules.action_broker import ExecutorRegistration, compose_action_boundary
from modules.action_contract import (
    ActionEffectClass, ActionRequest, ActionRiskClass, ActionSpec, ActionVerification,
    ExecutorOutcome, ExecutorStatus, ParameterRule, VerificationStatus, parameters_from_dict,
)

POLICY = "a2-observe-v1"
SPECS = {
    action: ActionSpec(
        action, 2, "skynet.timer", POLICY, ActionRiskClass.REVERSIBLE, ActionEffectClass.MEMORY,
        (ParameterRule("deadline", "integer", minimum=1),
         ParameterRule("generation", "integer", minimum=0),
         ParameterRule("permit_until", "integer", minimum=1),
         ParameterRule("prior_id", "string", max_bytes=32),
         ParameterRule("target", "string", max_bytes=32)),
    ) for action in ("SET_TIMER", "CANCEL_TIMER")
}


@dataclass(frozen=True)
class Snapshot:
    generation: int
    timer_id: str
    deadline: int
    state: str
    operation: str

    def active(self, now: int) -> bool:
        return self.state == "active" and self.deadline > now


class Observer(Protocol):
    def read(self) -> Snapshot: ...


class Writer(Protocol):
    def apply(self, request: ActionRequest) -> None: ...


def plan(key: str, scope: str, before: Snapshot, seconds: int | None,
         now: int, permit_until: int) -> ActionRequest:
    cancel = seconds is None
    if cancel and not before.active(now):
        raise ValueError("no_target")
    if not cancel and (type(seconds) is not int or not 1 <= seconds <= 86400):
        raise ValueError("duration_range")
    action = "CANCEL_TIMER" if cancel else "SET_TIMER"
    fields = dict(deadline=before.deadline if cancel else now + seconds,
                  generation=before.generation, permit_until=permit_until,
                  prior_id=before.timer_id, target=before.timer_id if cancel else key)
    request = ActionRequest(key, scope, action, 2, parameters_from_dict(fields))
    SPECS[action].check_request(request)
    return request


def matches(request: ActionRequest, observed: Snapshot, now: int) -> bool:
    p = dict(request.parameters)
    cancel = request.action == "CANCEL_TIMER"
    return (type(observed) is Snapshot and type(observed.generation) is int
            and type(observed.deadline) is int
            and observed.operation == request.request_id
            and observed.generation == p["generation"] + 1
            and observed.timer_id == p["target"] and observed.deadline == p["deadline"]
            and (observed.state == "cancelled" if cancel else observed.active(now)))


class _Attempt:
    def __init__(self, write, read, clock, step):
        self.write, self.read, self.clock, self.step = write, read, clock, step
        self.observed = None

    def execute(self, request, *, deadline_ns):
        self.write.apply(request)
        self.step("returned")
        return ExecutorOutcome(ExecutorStatus.SUCCEEDED)

    def verify(self, request, outcome):
        self.observed = self.read.read()
        self.step("observed")
        valid = matches(request, self.observed, self.clock())
        return ActionVerification(
            request.fingerprint(), SPECS[request.action].fingerprint(), outcome.fingerprint(),
            VerificationStatus.VERIFIED if valid else VerificationStatus.REJECTED)


def dispatch(request, writer: Writer, witness: Observer, clock, step):
    attempt = _Attempt(writer, witness, clock, step)
    spec = SPECS[request.action]
    issuer, broker = compose_action_boundary((ExecutorRegistration(spec, attempt, attempt),))
    try:
        grant = issuer.issue(request, ttl_ms=1000)
        return broker.execute(request, grant), attempt.observed
    finally:
        issuer.close()
