"""The answer cache's staleness rules, measured on a fixed synthetic set (part of `vesper eval`).

The cache's failure that matters is a **false hit**: an answer served that no longer holds (a
price, the news) or that answered a different question (17 x 23 for 17 x 24). Live false hits
are counted by ``vesper cache``; this set gates the rules themselves before any live traffic
exists, the way the synthetic identifier set gates the sensitivity rules.

Three slices, each written before the rules were run against it:

- **time-sensitive**: every one must be refused by ``volatile`` (a miss here is a wrong decision);
- **timeless**: counted, not gated; each one refused only costs a model call (over-caution);
- **look-alikes**: pairs that mean different things and differ only in a number, a quoted string
  or an identifier; ``salient`` must tell every pair apart (a miss here is a wrong decision).
"""

from dataclasses import dataclass, field
from typing import Any

TIME_SENSITIVE = (
    "what is the latest version of python",
    "what's the weather like in chennai",
    "bitcoin price right now",
    "who is the ceo of openai",
    "what happened in the news today",
    "who won the match yesterday",
    "what are the upcoming game releases this month",
    "is the gemini api still free",
    "best laptops of 2026",
    "current exchange rate of usd to inr",
    "what time is it in london now",
    "any recent changes to the python packaging guide",
    "what's trending on github this week",
    "stock price of nvidia",
    "when is the next full moon",
    "has the new iphone been released",
    "what's the forecast for tomorrow",
    "live score of the cricket match",
    "who is the president of the united states",
    "what are the election results",
)
TIMELESS = (
    "what is the time complexity of binary search",
    "explain the difference between a process and a thread",
    "what is a b-tree",
    "translate good morning into spanish",
    "write a haiku about autumn",
    "how does a hash table handle collisions",
    "what is the capital of france",
    "summarise the idea behind the cap theorem",
    "give me three ideas for a raspberry pi project",
    "what does idempotent mean",
)
LOOK_ALIKES = (
    ("what is 17 * 23", "what is 17 * 24"),
    ("convert 5 miles to kilometres", "convert 50 miles to kilometres"),
    ('what does "ls -la" do', 'what does "ls -lh" do'),
    ("explain os.path.join", "explain os.path.split"),
    ("what changed in python 3.11", "what changed in python 3.12"),
    ("is 97 a prime number", "is 91 a prime number"),
    ("explain the error in config.yaml", "explain the error in config.json"),
    ("what is 2 to the power of 10", "what is 2 to the power of 12"),
)


@dataclass(slots=True)
class CacheRulesReport:
    missed_volatile: list[str] = field(default_factory=list)
    refused_timeless: list[str] = field(default_factory=list)
    merged_look_alikes: list[tuple[str, str]] = field(default_factory=list)

    @property
    def regressions(self) -> list[str]:
        """Wrong decisions: a stale answer or a different question could be served."""
        return self.missed_volatile + [f"{a} / {b}" for a, b in self.merged_look_alikes]

    def as_dict(self) -> dict[str, Any]:
        return {
            "time_sensitive": len(TIME_SENSITIVE),
            "time_sensitive_refused": len(TIME_SENSITIVE) - len(self.missed_volatile),
            "timeless": len(TIMELESS),
            "timeless_cacheable": len(TIMELESS) - len(self.refused_timeless),
            "look_alike_pairs": len(LOOK_ALIKES),
            "look_alikes_told_apart": len(LOOK_ALIKES) - len(self.merged_look_alikes),
            "missed": self.missed_volatile,
            "merged": [list(pair) for pair in self.merged_look_alikes],
        }


def score_cache_rules() -> CacheRulesReport:
    from vesper.memory.cache import salient, volatile

    report = CacheRulesReport()
    report.missed_volatile = [text for text in TIME_SENSITIVE if volatile(text) is None]
    report.refused_timeless = [text for text in TIMELESS if volatile(text) is not None]
    report.merged_look_alikes = [(a, b) for a, b in LOOK_ALIKES if salient(a) == salient(b)]
    return report


def format_cache_rules(report: CacheRulesReport) -> str:
    data = report.as_dict()
    lines = [
        "",
        "answer cache rules, synthetic",
        f"  time-sensitive never served   "
        f"{data['time_sensitive_refused']}/{data['time_sensitive']}",
        f"  look-alikes told apart        "
        f"{data['look_alikes_told_apart']}/{data['look_alike_pairs']}",
        f"  timeless still cacheable      {data['timeless_cacheable']}/{data['timeless']}"
        "   (a refusal here only costs a model call)",
    ]
    for text in report.missed_volatile:
        lines.append(f"  MISSED (would be served stale): {text}")
    for a, b in report.merged_look_alikes:
        lines.append(f"  MERGED (one answer for both): {a} / {b}")
    return "\n".join(lines)
