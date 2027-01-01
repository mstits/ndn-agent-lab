"""Fixed English regression cases. No network, model provider, or real profile required."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from semantic_trial import CASES, MODEL, UNRELATED

RECORDS = CASES + [
    (
        "Bike repair",
        "Fix a flat bicycle tire with a patch kit in the shed.",
        "The wheel on my bike has a puncture",
    ),
    ("Rail reservation", "Purchase a train ticket at the station counter.", "How can I book rail travel?"),
    (
        "Server backup",
        "Nightly database snapshots are stored on the secondary server.",
        "Where do our nightly database copies go?",
    ),
    (
        "Release rollback",
        "Deploy the preceding stable build when a new version fails.",
        "Undo a broken software release",
    ),
    (
        "Travel expenses",
        "Upload receipts for business trips to the reimbursement portal.",
        "How do I claim money back for work travel?",
    ),
    (
        "Expense approval",
        "A department manager signs spending requests above five hundred dollars.",
        "Who approves large purchases?",
    ),
    (
        "Meeting room",
        "Use the shared calendar to reserve a conference space.",
        "Book a room for the team discussion",
    ),
    (
        "Remote meeting",
        "The video conference link is attached to the invitation.",
        "Where is the URL to join the online call?",
    ),
    (
        "Library returns",
        "Place borrowed books in the drop box after hours.",
        "Return a novel when the library is closed",
    ),
    ("Warehouse receiving", "Unload incoming freight at loading dock twelve.", "Where do deliveries arrive?"),
    ("Train delays", "Check the platform display for late arrivals.", "Is my train running behind schedule?"),
    (
        "Storm shelter",
        "During a tornado move to the basement away from windows.",
        "Where do I go during a twister?",
    ),
    ("Plant care", "Water the indoor herbs every Tuesday morning.", "When should the basil get watered?"),
    (
        "Pet care",
        "Feed the dog twice daily, after sunrise and before sunset.",
        "How often does our puppy eat?",
    ),
    (
        "Building access",
        "Employees enter through the north door with their ID badge.",
        "Which entrance can staff use?",
    ),
    ("Visitor badge", "Guests collect a temporary pass from reception.", "Where do visitors sign in?"),
    (
        "Parcel tracking",
        "Look up the courier reference number in the shipping email.",
        "How can I trace a package in transit?",
    ),
    (
        "Waste collection",
        "Take recycling bins outside on Thursday evening.",
        "When is trash day for recyclables?",
    ),
    (
        "Network outage",
        "If the internet connection fails, restart the office router.",
        "The office WiFi is down",
    ),
    (
        "Network latency",
        "Measure round trip time between the two forwarders.",
        "Check packet delay on the network",
    ),
    (
        "Account creation",
        "New hires request a user profile through onboarding.",
        "How does a new employee get an account?",
    ),
    (
        "Coffee machine",
        "Clean the espresso maker with descaling solution monthly.",
        "How to remove limescale from the coffee pot",
    ),
    (
        "Shipping deadline",
        "Outgoing parcels must be labeled by noon for same-day dispatch.",
        "When is the cutoff for sending a package today?",
    ),
    (
        "Conference venue",
        "The annual engineering summit will be held in Lisbon.",
        "Which city hosts our engineering conference?",
    ),
]
NEGATIVES = UNRELATED + [
    "Translate a poem into Portuguese",
    "Who wrote Hamlet?",
    "Explain continental drift",
    "What is the boiling point of gold?",
    "Give me a pasta recipe",
    "How many strings are on a violin?",
    "What is the square root of 144?",
    "Who won the world cup?",
    "Describe the rings of Saturn",
]
# Written after freezing the ranking changes. Each paraphrase maps to one topic.
FOLLOWUP = {
    "Battery maintenance": "My batteries are flat. How can I charge them?",
    "Vehicle service": "Where should the mechanic fit replacement tires?",
    "Flight arrangements": "How do I reserve a seat on an airplane?",
    "Access recovery": "I've been locked out because I forgot my password",
    "Food storage": "What keeps vegetables from spoiling?",
    "Weather warning": "Do I need an umbrella tonight?",
    "Document archive": "Where should extra copies of my documents be kept?",
    "Harbor operations": "What should the crew examine before leaving port?",
    "Bike repair": "Is there anything to mend a bicycle puncture?",
    "Rail reservation": "Where can I buy tickets for the train?",
    "Server backup": "On which machine are our database snapshots?",
    "Release rollback": "How do we restore an earlier deployment?",
    "Travel expenses": "What paperwork is needed to reimburse a trip?",
    "Expense approval": "Who has to sign off on a costly spending request?",
    "Meeting room": "How do we reserve a space to meet in person?",
    "Remote meeting": "How do I connect to the video conference?",
    "Library returns": "Where can I drop off books in the evening?",
    "Warehouse receiving": "Which bay accepts inbound cargo?",
    "Train delays": "Where can I check whether the next train is late?",
    "Storm shelter": "Where should I take cover in a tornado?",
    "Plant care": "What day do we irrigate the houseplants?",
    "Pet care": "When is dinner for the dog?",
    "Building access": "How do employees get inside the building?",
    "Visitor badge": "Where does a guest get a pass?",
    "Parcel tracking": "Which number lets me locate a shipment?",
    "Waste collection": "When do the recycling containers go out?",
    "Network outage": "What should I reboot if the internet goes offline?",
    "Network latency": "How can we tell how long a packet takes to get back?",
    "Account creation": "How do we set up access for a newly hired person?",
    "Coffee machine": "How often does the espresso machine need cleaning?",
    "Shipping deadline": "How late can I label an outgoing parcel?",
    "Conference venue": "Where are the engineers gathering this year?",
}
OTHER = [
    "What is the distance to Mars?",
    "Identify the painter of Guernica",
    "How do I knit a sweater?",
    "Which currency is used in Japan?",
    "List prime numbers under twenty",
    "How does a piano produce sound?",
    "Translate hello into Welsh",
    "Who won the marathon?",
    "How do I tune a guitar?",
    "Describe the water cycle",
    "What is a neural network?",
    "What age counts as a senior citizen?",
]

ROOT = Path(__file__).resolve().parent
BINARY = ROOT.parent / "ndn-svs-rs/target/release/ndn-agent"


def evaluate(binary, archive=False, followup=False, sdk=False):
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "reader"

        def run(op, *args, data=None):
            return json.loads(subprocess.check_output([binary, op, profile, *args], input=data, text=True))

        run("init", "reader", "/lab/retrieval")
        run("semantic", MODEL)
        if archive:
            run("init-index")
            run("archive", data="".join(json.dumps({"topic": k, "text": v}) + "\n" for k, v, _ in RECORDS))
        else:
            for title, text, _ in RECORDS:
                run("remember", title, data=text)
        if sdk:
            import ndn_core

            reader = ndn_core.Agent(profile)
        questions = [(t, FOLLOWUP[t] if followup else q) for t, _, q in RECORDS]
        unrelated = OTHER if followup else NEGATIVES
        rows = []
        for expected, task in questions + [(None, q) for q in unrelated]:
            hits = (reader.prepare(task) if sdk else run("prepare", task))["evidence"]
            rows.append({"query": task, "expected": expected, "topics": [h["topic"] for h in hits]})
        yes, no = rows[: len(RECORDS)], rows[len(RECORDS) :]
        return {
            "store": "archive" if archive else "active",
            "positives": len(yes),
            "negatives": len(no),
            "top1": sum(r["topics"][:1] == [r["expected"]] for r in yes),
            "top3": sum(r["expected"] in r["topics"] for r in yes),
            "wrongFirst": sum(bool(r["topics"] and r["topics"][0] != r["expected"]) for r in yes),
            "abstentions": sum(not r["topics"] for r in no),
            "rows": rows,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--archive", action="store_true")
    parser.add_argument("--followup", action="store_true")
    parser.add_argument("--sdk", action="store_true", help="Reuse the Python binding for retrieval")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.binary, args.archive, args.followup, args.sdk), indent=2))
