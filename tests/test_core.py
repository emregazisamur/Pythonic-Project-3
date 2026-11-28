# Module: tests/test_core.py
# Open task pool: Any team member can add unit tests here.
# Covered PDF Topics: Week 10 - Database-free rule testing with InMemoryRepository, OOP invariants

def test_rule_decision_changes_with_input() -> None:
    """
    Purpose: Verifies that changing price or upcoming sale dates flips decision between 'wait_for_sale' and 'buy_now'.
    Args: None.
    Returns: None.
    Raises:
        AssertionError: If expected alert decision is not produced.
    PDF Topic: Week 10 Slide 77 & Week 11 ("Show an input that changes the decision").
    """
    ...


def test_duplicate_alert_is_ignored() -> None:
    """
    Purpose: Ensures running evaluate_rules twice on the same snapshot produces 0 duplicate alerts.
    Args: None.
    Returns: None.
    Raises:
        AssertionError: If duplicate alert is created.
    PDF Topic: Week 9 Slide 35 ("Two buyers, one item" idempotency).
    """
    ...


def test_money_addition_and_user_encapsulation() -> None:
    """
    Purpose: Verifies Money.__add__ currency safety and User.monthly_budget_try read-only protection.
    Args: None.
    Returns: None.
    Raises:
        AssertionError: If OOP constraints fail.
    PDF Topic: Week 10 Slides 59-60 & 70.
    """
    ...