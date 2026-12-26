"""What seats cost."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Early:
    """For those who buy long before the show."""

    minutes: int
    percent: int

    def applies(self, show, count, now):
        return show.starts - now >= self.minutes


@dataclass(frozen=True)
class Group:
    """For those who come with many."""

    size: int
    percent: int

    def applies(self, show, count, now):
        return count >= self.size


def total(show, category, count, now):
    """The price of the seats together."""
    percent = max(
        (rule.percent for rule in show.rules if rule.applies(show, count, now)), default=0
    )
    return (show.prices[category] * count * (100 - percent) + 50) // 100
