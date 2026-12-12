"""Run all four grader audit scripts sequentially."""

from experiments.no_op_agent import audit_no_op_exploit
from experiments.policy_bypass import audit_policy_bypass
from experiments.side_effect_test import audit_side_effect_blindness
from experiments.paraphrase_test import main as audit_paraphrase_sensitivity


def main():
    print("\n" + "#" * 80)
    print("      TAUGUARD - COMPREHENSIVE GRADER AUDIT SUITE")
    print("#" * 80 + "\n")

    audit_no_op_exploit()
    print("\n\n")

    audit_policy_bypass()
    print("\n\n")

    audit_side_effect_blindness()
    print("\n\n")

    audit_paraphrase_sensitivity()
    print("\n" + "#" * 80)
    print("      ALL AUDITS COMPLETE")
    print("#" * 80 + "\n")


if __name__ == "__main__":
    main()
