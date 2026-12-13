"""Present decisions, source evidence, and the simulated clock for one case."""

from datetime import timedelta
import json
from pathlib import Path

from .engine import RenewalEngine, visible_document
from .storage import EPOCH, INDIA, MINUTE, Snapshot, format_time, parse_time


OPENING_QUESTIONS = ("x29e267e6f08b", "x3f117b2f2c07")
RECOMMENDATIONS = {
    "request_hold": "Review a capacity-only request before the booking cutoff.",
    "pause_contact": "Resolve the VP’s contact pause internally before approaching the supplier.",
    "review_price": "Review the approved quote. The capacity hold is still outstanding.",
    "closed": "The delivery proves a temporary capacity hold. Close the follow-up.",
    "escalate": "Escalate internally. The cutoff passed without a qualifying hold.",
}


def replay_time(instant):
    stamp = (EPOCH + timedelta(microseconds=instant)).astimezone(INDIA)
    precision = "microseconds" if stamp.microsecond else "seconds" if stamp.second else "minutes"
    return stamp.isoformat(timespec=precision)


def label_time(instant):
    return (EPOCH + timedelta(microseconds=instant)).astimezone(INDIA).strftime("%I:%M %p").lstrip("0")


def inr(amount):
    return f"₹{amount:,}"


def choose_question(snapshot, question_id=None):
    if question_id:
        matches = snapshot.rows("questions", id=question_id)
        if len(matches) != 1:
            raise ValueError("The question ID must identify one supplied question")
        return matches[0]

    for sample in OPENING_QUESTIONS:
        matches = snapshot.rows("questions", id=sample)
        if len(matches) == 1:
            return matches[0]

    groups = {}
    for question in snapshot.rows("questions"):
        key = question["org"], question["task"], question["viewer"]
        groups.setdefault(key, []).append(question)
    if not groups:
        raise ValueError("The snapshot contains no questions to replay")
    # Choose the case with the most distinct moments in a replacement fixture.
    ordered = sorted(groups.values(), key=lambda items: -len({row["at"] for row in items}))
    return min(ordered[0], key=lambda question: (question["at"], question["id"]))


class ReplayService:
    def __init__(self, snapshot, folder, question_id=None):
        self.snapshot = snapshot
        self.folder = Path(folder)
        self.engine = RenewalEngine(snapshot)
        self.opening = choose_question(snapshot, question_id)
        self.date = format_time(self.opening["at"])[:10]
        self.questions = {}
        checkpoints = snapshot.rows("questions", **{
            key: self.opening[key] for key in ("org", "task", "viewer")
        })
        for question in sorted(checkpoints, key=lambda row: (row["at"], row["id"])):
            if format_time(question["at"])[:10] == self.date:
                self.questions.setdefault(question["at"], question)
        self.questions[self.opening["at"]] = self.opening
        self.checkpoints = [
            {"at": replay_time(at), "label": label_time(at)}
            for at in sorted(self.questions)
        ]

    def question_at(self, instant):
        return self.questions.get(instant, dict(self.opening, id=None, at=instant))

    def checked_time(self, timestamp):
        try:
            instant = parse_time(timestamp)
            date = format_time(instant)[:10]
        except (ValueError, OverflowError) as error:
            raise ValueError("Enter a valid time with a UTC offset") from error
        if date != self.date:
            raise ValueError("Choose a time on the case date in India time")
        return instant

    def state(self, at=None, compare_to=None):
        selected = self.opening["at"] if at is None else self.checked_time(at)
        if compare_to is None:
            previous = max((point for point in self.questions if point < selected), default=None)
        else:
            previous = self.checked_time(compare_to)
            if previous >= selected:
                raise ValueError("The comparison time must be before the selected time")
        result = self.engine.evaluate(self.question_at(selected), explain=True)
        case = {"date": self.date, "title": None, "viewer": None, "org": None, "task_id": None, "quantity": None}
        response = {
            "case": case, "at": replay_time(selected), "compare_to": None, "checkpoints": [],
            "answer": result.answer, "denied": result.denied, "owner_name": None, "hold_until": None,
            "timeline": [], "evidence": [], "changes": [], "reminder": None, "draft": None,
            "financials": None, "deadline": None,
            "recommendation": "This case is unavailable at the selected time.",
        }
        if result.denied:
            return response

        compared = self.engine.evaluate(self.question_at(previous)) if previous is not None else None
        if compared and compared.denied:
            previous, compared = None, None
        owner_name = result.owner["name"] if result.owner else None
        case.update(title=result.task["title"], viewer=result.viewer["name"] if result.viewer else None,
                    org=result.task["org"], task_id=result.task["id"],
                    quantity=result.terms.get("quantity") if result.terms else None)
        next_step = result.answer["next"] or {}
        response.update(
            checkpoints=self.checkpoints, owner_name=owner_name, evidence=result.evidence,
            compare_to=replay_time(previous) if previous is not None else None,
            timeline=self.timeline(result, previous),
            changes=self.changes(compared, result) if compared else [],
            hold_until=format_time(result.terms.get("hold_until")) if result.terms else None,
            draft=self.draft(result), reminder=self.reminder(result, owner_name),
            financials=result.financials, deadline=self.deadline(result),
            recommendation=RECOMMENDATIONS.get(next_step.get("action"), "No eligible agreement is visible yet."),
        )
        return response

    def timeline(self, result, previous):
        at, task = result.at, result.task
        scope = {key: task[key] for key in ("org", "room")}
        directory = self.snapshot.rows("staff", org=task["org"])
        names = {person["id"]: person["name"] for person in directory}
        emails = {person["email"].casefold(): person["name"] for person in directory}
        events = []
        documents = {doc["id"]: doc for doc in self.snapshot.rows("documents", **scope, at=at)
                     if visible_document(doc, at)}
        receipt = (result.answer["followup"] or {}).get("receipt")

        def add(row, kind, title, detail):
            events.append((row["at"], {
                "at": replay_time(row["at"]), "kind": kind, "title": title,
                "detail": detail, "source_id": row["id"],
                "is_new": previous is not None and row["at"] > previous,
            }))

        add(task, "task", task["title"], f"Follow-up promised for {label_time(task['due'])} IST.")
        for row in self.snapshot.rows("mail", **scope, at=at):
            if row["files"] and not any(file_id in documents for file_id in row["files"]) and row["id"] != receipt:
                continue
            sender = emails.get(row["sender"].casefold(), row["sender"])
            detail = "This delivery satisfies the booking terms." if row["id"] == receipt else None
            add(row, "mail", f"{sender} · {row['delivery']}", detail)
        for row in self.snapshot.rows("chat", **scope, at=at):
            name = names.get(row["writer"], "Team member")
            title = f"{name} · chat" if row["link"] == task["id"] else f"{name} · another task"
            if row["link"] == task["id"] or row["text"].casefold().startswith("done"):
                detail = "Linked to this reservation task." if row["link"] == task["id"] else "Linked to a separate task."
                add(row, "chat", title, detail)
        for row in self.snapshot.rows("handoffs", **scope, task=task["id"], at=at):
            add(row, "handoff", f"Handoff {row['status']}", f"Proposed owner: {names.get(row['to'], row['to'])}.")
        agreement = result.answer["agreement"] or {}
        for document_id in [agreement.get("source"), *agreement.get("riders", ())]:
            if document_id is not None:
                doc = documents[document_id]
                label = "Signed agreement" if doc["kind"] == "agreement" else "Effective amendment"
                add(doc, "agreement", label, doc["title"])
        price = result.answer["price"]
        if price:
            for row in self.snapshot.rows("signoffs", **scope, quote=price["quote"], at=at):
                add(row, "approval", f"{names.get(row['by'], 'Officer')} · sign-off",
                    f"Decision on the selected quote: {row['decision']}.")
        for row in self.snapshot.rows("reminders", **scope, task=task["id"], at=at):
            name = names.get(row["owner"], "Owner")
            add(row, "reminder", f"{name} · reminder {row['status']}", f"Scheduled for {label_time(row['due'])} IST.")
        events.sort(key=lambda item: (item[0], item[1]["source_id"]), reverse=True)
        return [event for _, event in events]

    def changes(self, before, after):
        changes = []

        def add(label, old, new):
            if old != new:
                changes.append({"field": label, "before": old, "after": new})

        earlier, now = before.answer, after.answer
        scope = {key: after.task[key] for key in ("org", "room")}
        add("Owner", before.owner["name"] if before.owner else None,
            after.owner["name"] if after.owner else None)
        add("Capacity hold", (earlier["followup"] or {}).get("state"), (now["followup"] or {}).get("state"))
        old_price, new_price = earlier["price"], now["price"]
        old_visible = True
        if old_price != new_price:
            old_label = inr(old_price["annual"]) + " per year" if old_price else "No eligible quote"
            if old_price:
                old_doc = next(iter(self.snapshot.rows("documents", **scope, id=old_price["quote"])), None)
                old_visible = old_doc is not None and visible_document(old_doc, after.at)
                if not old_visible:
                    old_label = "Previous quote is no longer available"
            new_label = inr(new_price["annual"]) + " per year" if new_price else "No eligible quote"
            add("Recurring price", old_label, new_label)
            if old_price and new_price and old_price["quote"] != new_price["quote"] and old_label == new_label:
                changes.append({"field": "Quote", "before": "Earlier revision", "after": "Replacement revision"})
        for title, officer in (("Finance vote", "finance"), ("VP vote", "vp")):
            old_vote = self.vote_status(earlier["approval"], officer, scope) if old_visible else "Previous quote unavailable"
            add(title, old_vote, self.vote_status(now["approval"], officer, scope))
        old_clearance = "Cleared" if (earlier["approval"] or {}).get("cleared") else "Pending"
        add("Price clearance", old_clearance if old_visible else "Previous quote unavailable",
            "Cleared" if (now["approval"] or {}).get("cleared") else "Pending")
        add("Supplier contact", "Paused" if (earlier["approval"] or {}).get("paused") else "Open",
            "Paused" if (now["approval"] or {}).get("paused") else "Open")
        old_action = (earlier["next"] or {}).get("action")
        if not old_visible and old_action in {"review_price", "request_hold"}:
            old_action = "Previous quote unavailable"
        add("Next action", old_action, (now["next"] or {}).get("action"))
        add("Reminder proposal", (earlier["next"] or {}).get("reminder"), (now["next"] or {}).get("reminder"))
        return changes

    def vote_status(self, approval, officer, scope):
        vote_id = (approval or {}).get(officer)
        if vote_id is None:
            return "Awaiting sign-off"
        vote = self.snapshot.rows("signoffs", **scope, id=vote_id)[0]
        return vote["decision"].capitalize()

    @staticmethod
    def deadline(result):
        if not result.terms:
            return None
        cutoff = result.terms["cutoff"]
        return {"cutoff": replay_time(cutoff), "remaining_seconds": max(0, (cutoff - result.at + 999_999) // 1_000_000)}

    @staticmethod
    def draft(result):
        if (result.answer["next"] or {}).get("action") != "request_hold":
            return None
        terms = result.terms
        capacity = f"the {terms['quantity']} buses" if terms["quantity"] else "the requested bus capacity"
        until = f" until {label_time(terms['hold_until'])} IST on {format_time(terms['hold_until'])[:10]}" if terms["hold_until"] else ""
        return {
            "to": terms["desk"], "subject": f"Capacity hold for {terms['lot']}",
            "body": (f"HOLD {terms['lot']} / Capacity request\n\nPlease hold {capacity}{until}. "
                     "This capacity reservation request does not constitute acceptance of the revised commercial terms. "
                     "Please confirm receipt."),
        }

    def reminder(self, result, owner_name):
        step = result.answer["next"]
        if step is None or step["reminder"] == "none":
            return None
        current_owner = owner_name or "Assigned buyer"
        if step["reminder"] == "cancel":
            scope = {key: result.task[key] for key in ("org", "room")}
            ledger = self.snapshot.rows("reminders", **scope, id=step["ledger"])[0]
            owner = self.engine.staff(scope["org"], ledger["owner"])
            owner_name = owner["name"] if owner else None
        ring = result.task["due"] - 15 * MINUTE
        cutoff = f"{label_time(result.terms['cutoff'])} IST"
        lot = result.terms["lot"]
        reviewer = result.viewer["name"] if result.viewer else "the procurement lead"
        messages = {
            "request_hold": f"{current_owner}, review the capacity-only request for {lot} and arrange delivery to "
                            f"{result.terms['desk']} before {cutoff}. Keep the commercial renewal separate.",
            "review_price": f"{current_owner}, take the cleared quote to {reviewer} for review. The capacity hold is still "
                            f"outstanding and the booking window closes at {cutoff}.",
            "pause_contact": f"{current_owner}, resolve the supplier-contact pause with the VP internally before "
                              f"the {cutoff} cutoff. Wait for clearance before contacting the supplier.",
            "closed": f"{current_owner}, the booking desk received the hold before {cutoff}. "
                      "Cancel the recorded follow-up reminder and keep the receipt for review.",
            "escalate": f"{current_owner}, the {cutoff} cutoff passed without a qualifying delivery. "
                        "Escalate the missed hold internally and cancel the recorded follow-up reminder.",
        }
        return {
            "action": step["reminder"], "ring": step["ring"], "owner": owner_name,
            "overdue": step["ring"] is not None and result.at > ring, "ledger": step["ledger"],
            "message": messages[step["action"]],
        }

    def duplicate_check(self, at=None):
        selected = self.checked_time(at) if at is not None else None
        context = self.question_at(selected) if selected is not None else self.opening
        visible = self.engine.evaluate(context)
        if visible.denied:
            raise ValueError("This case is unavailable for a replay check")
        task = visible.task
        upper = selected if selected is not None else max(self.questions)
        handoffs = self.snapshot.rows("handoffs", org=task["org"], room=task["room"],
                                      task=task["id"], status="accepted", at=upper)
        event = min(handoffs, key=lambda row: (row["at"], row["id"]), default=None)
        if event is None:
            raise ValueError("No accepted handoff is visible at the selected time")
        instant = selected if selected is not None else min(point for point in self.questions if point >= event["at"])
        question = self.question_at(instant)
        initial = self.engine.evaluate(question)
        if initial.denied:
            raise ValueError("This event is unavailable for a replay check")
        with (self.folder / "handoffs.jsonl").open(encoding="utf-8-sig") as stream:
            source = next(row for row in (json.loads(line) for line in stream if line.strip())
                          if row["org"] == event["org"] and row["id"] == event["id"])
        scope = {key: task[key] for key in ("org", "room")}
        ledger = self.snapshot.rows("reminders", **scope, task=task["id"], at=instant)
        with Snapshot.from_folder(self.folder, extra_rows={"handoffs": [source, source]}) as repeated:
            result = RenewalEngine(repeated).evaluate(question)
            stored = len(repeated.rows("handoffs", org=event["org"], id=event["id"]))
            unchanged = ledger == repeated.rows("reminders", **scope, task=task["id"], at=instant)
        initial_action = (initial.answer["next"] or {}).get("reminder")
        action = (result.answer["next"] or {}).get("reminder")
        visible = {"keep", "create", "replace"}
        return {
            "event_id": event["id"], "at": replay_time(instant), "same_decision": result.answer == initial.answer,
            "identical_events": 2, "stored_events": stored, "visible_reminders": int(action in visible),
            "previous_visible_reminders": int(initial_action in visible), "ledger_unchanged": unchanged,
            "owner_name": result.owner["name"] if result.owner else None, "reminder_action": action,
        }
