from __future__ import annotations

from dataclasses import asdict, dataclass, field

# severity order: what a FAILED rule does to the decision
SEVERITY_RANK = {"pass": 0, "info": 0, "signal": 1, "partial": 2, "hold": 3, "freeze": 4, "reject": 5}


@dataclass
class RuleResult:
    rule_id: str
    defence: str
    name: str
    passed: bool
    severity: str            # effect if failed: signal | partial | hold | freeze | reject ; "info" for pass-only facts
    message: str
    evidence: dict = field(default_factory=dict)
    weight: float = 0.0      # contribution to a defence score (duplicate / fraud risk)
    na: bool = False         # rule not applicable for this invoice

    def to_dict(self):
        return asdict(self)


def P(rule_id, defence, name, message, evidence=None, na=False):
    return RuleResult(rule_id, defence, name, True, "info", message, evidence or {}, 0.0, na)


def F(rule_id, defence, name, severity, message, evidence=None, weight=0.0):
    return RuleResult(rule_id, defence, name, False, severity, message, evidence or {}, weight)
