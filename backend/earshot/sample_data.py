"""Synthetic conversations for the demo, local development and the delivery benchmark."""
import random
from datetime import UTC, datetime, timedelta

AGENTS = ["Asha Rao", "Dev Patel", "Meera Nair", "Kabir Singh", "Tara Bose", "Imran Ali"]
CUSTOMERS = ["Ravi Traders", "Lotus Clinic", "Blue Kite Travel", "Anand Textiles", "Sunrise School",
             "Metro Diagnostics", "Green Leaf Foods", "Pixel Print House", "Harbour Logistics", "Nova Interiors"]
OPEN = ["Hello, this is {agent}. How can I help you today?", "Good morning, {agent} here. What can I do for you?",
        "Yes, tell me."]
ISSUES = ["The app keeps crashing when I open a report.", "I have been waiting four days for a reply.",
          "We were charged twice this month.", "The new billing page is confusing.", "The line keeps dropping."]
OBJECTIONS = ["Honestly it is too expensive for a team our size.", "It is not the right time, maybe next quarter.",
              "I need to check with my manager first.", "It doesn't integrate with our CRM."]
CHURN = ["I want to cancel the plan.", "We are switching to {rival} next month.", "We will not renew this year."]
BUYING = ["This looks great. How do we get started?", "Please send me a quote for ten users.",
          "We want to add more seats."]
CLOSE_GOOD = ["Thank you, that was helpful.", "Perfect, thanks."]
CLOSE_BAD = ["This is unacceptable.", "I am really disappointed."]
SORRY = ["I'm sorry about that. I will check it now.", "I understand. I'll raise it with the team today.", "Okay."]
RISKY = "I guarantee you results within a week."


def conversations(n: int, days: int, seed: int = 7, until: datetime | None = None) -> list[dict]:
    rng, until = random.Random(seed), until or datetime.now(UTC)
    skill = {a: 0.35 + 0.1 * i for i, a in enumerate(AGENTS)}
    out = []
    for i in range(n):
        agent, good = rng.choice(AGENTS), rng.random()
        rival = rng.choice(["Voxly", "Callnest", "Ringora"])
        polite = rng.random() < skill[agent] + 0.2
        lines = [f"Agent: {(OPEN[rng.randrange(2)] if polite else OPEN[2]).format(agent=agent.split()[0])}"]
        if good < 0.40:
            lines += [f"Customer: {rng.choice(BUYING)}",
                      f"Agent: {'Great, how many people will use it? I will send it today.' if polite else 'Okay.'}"]
            if rng.random() < 0.4:
                lines += [f"Customer: {rng.choice(OBJECTIONS)}",
                          f"Agent: {RISKY if rng.random() < 0.12 else rng.choice(SORRY)}"]
            lines.append(f"Customer: {rng.choice(CLOSE_GOOD)}")
        else:
            lines += [f"Customer: {rng.choice(ISSUES)}", f"Agent: {rng.choice(SORRY[:2]) if polite else SORRY[2]}"]
            if good > 0.75:
                lines.append(f"Customer: {rng.choice(CHURN).format(rival=rival)} {rng.choice(CLOSE_BAD)}")
            else:
                lines.append(f"Customer: {rng.choice(CLOSE_GOOD if polite else CLOSE_BAD)}")
        lines.append("Agent: Thank you for your time. Have a good day." if polite else "Agent: Bye.")
        started = until - timedelta(minutes=rng.randrange(1, days * 24 * 60))
        out.append({"external_id": f"sample-{seed}-{i}", "agent": agent, "customer": rng.choice(CUSTOMERS),
                    "channel": rng.choices(["call", "chat", "email"], [6, 3, 1])[0],
                    "started_at": started.isoformat(), "duration_s": rng.randrange(60, 1500),
                    "transcript": "\n".join(lines)})
    return out
