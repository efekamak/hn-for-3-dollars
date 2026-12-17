"""The questions Jev answers about every comment.

This file is the single source of truth: the runner sends exactly these questions, and the
analysis reads answers back by the same names. Changing a question changes what the
published numbers mean, so a change here needs a new run, not a partial one.
"""

from typesafe_sdk import Choice, Noul, Score

MODEL = "jev-latest"

# Bumped whenever a question changes. v1 asked about "dismissive, sarcastic or condescending
# toward someone or something", which also caught plain criticism of products and ideas; see
# data/validation/ for the comparison that replaced it.
QUESTION_VERSION = 2

# Ordered, so answers can be stored compactly as probability lists in this order.
TOPICS: dict[str, str] = {
    "ai": "AI, machine learning, LLMs, chatbots",
    "programming": "programming languages, developer tools, software engineering",
    "startups": "startups, business, products, venture capital",
    "crypto": "cryptocurrency, blockchain, web3",
    "work": "jobs, careers, hiring, pay, remote work",
    "security": "security, privacy, surveillance",
    "big_tech": "big tech companies, regulation, antitrust",
    "science": "science, hardware, space, energy",
    "society": "politics, economics, culture, society",
    "other": "anything else, or too short to tell",
}

SENTIMENT_LEVELS = ["very negative", "negative", "neutral", "positive", "very positive"]

QUESTIONS = {
    "topic": Choice(
        instructions="Main topic of this Hacker News comment",
        criteria=TOPICS,
    ),
    "sentiment": Score(
        instructions="The comment's attitude toward what it discusses",
        criteria=SENTIMENT_LEVELS,
    ),
    "snark": Noul(
        instructions="The comment uses sarcasm, mockery or a condescending tone toward people.",
        criteria={
            "true": "Sarcastic, mocking, condescending or contemptuous toward a person or group",
            "false": "Sincere: neutral, friendly or plainly critical. Disagreeing with or criticizing "
            "a product or idea in plain words is not snark.",
        },
    ),
    "substantive": Noul(
        instructions="The comment adds information, experience or an argument, not just a quip or reaction.",
    ),
}


def state_for(comment: dict) -> dict:
    """What Jev sees: the thread title for context, and the comment. Never the author."""
    state = {"comment": comment["text"]}
    if comment.get("story_title"):
        state = {"thread_title": comment["story_title"], **state}
    return state
