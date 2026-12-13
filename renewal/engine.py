"""Resolve the five Renewal decisions using the question's historical clock."""

from dataclasses import dataclass, field
import re
from typing import Optional

from .parsing import amendment_series, charges, contract_terms
from .storage import MINUTE, format_time


GROUPS = ("agreement", "price", "approval", "followup", "next")
FIFTEEN_MINUTES = 15 * MINUTE
FLEET_CLAIM = re.compile(r"\bthe fleet increase is\s+[+-]?\d+(?:\.\d+)?%[.!]?", re.IGNORECASE)


def latest(records):
    return max(records, key=lambda row: (row["at"], row["id"]), default=None)


def visible_document(doc, at):
    effective = doc["effective"]
    return (
        doc["at"] <= at
        and effective is not None
        and effective <= at
        and (doc.get("access_ends") is None or at < doc["access_ends"])
    )


def basis_points(increase, current):
    magnitude, remainder = divmod(abs(increase) * 10_000, current)
    rounded = magnitude + (2 * remainder >= current)
    return rounded if increase >= 0 else -rounded


def same_email(address, expected):
    return address.casefold() == expected.casefold()


def record_id(row):
    return row["id"] if row else None


def charge_excerpt(text, names):
    return "\n".join(
        line.strip() for line in text.splitlines() if line.split("|", 1)[0].strip().casefold() in names
    )


@dataclass
class Evaluation:
    answer: dict
    at: int
    explain: bool = False
    task: Optional[dict] = None
    viewer: Optional[dict] = None
    owner: Optional[dict] = None
    terms: Optional[dict] = None
    financials: Optional[dict] = None
    evidence: list = field(default_factory=list)

    @property
    def denied(self):
        return self.task is None

    def cite(self, kind, record, title, detail, excerpt=None):
        if self.explain and record is not None:
            item = {"kind": kind, "title": title, "detail": detail, "source_id": record["id"],
                    "at": format_time(record["at"])}
            if excerpt:
                item["excerpt"] = excerpt
            self.evidence.append(item)


class RenewalEngine:
    def __init__(self, snapshot):
        self.snapshot = snapshot

    def staff(self, org, staff_id):
        return next(iter(self.snapshot.rows("staff", org=org, id=staff_id)), None)

    def evaluate(self, question, *, explain=False):
        org, at = question["org"], question["at"]
        result = Evaluation(dict.fromkeys(GROUPS), at, explain=explain)
        result.answer = {"q": question["id"], **result.answer}
        task = next(iter(self.snapshot.rows("tasks", org=org, id=question["task"], at=at)), None)
        if task is None:
            return result

        scope = {"org": org, "room": task["room"]}
        grant = latest(self.snapshot.rows("access", **scope, viewer=question["viewer"], at=at))
        if grant is None or grant["state"] != "grant":
            return result

        result.task = task
        result.viewer = self.staff(org, question["viewer"])
        result.cite("task", task, "Follow-up assigned", task["title"])
        contract = next(iter(self.snapshot.rows("documents", **scope, id=task["source"], at=at)), None)
        if not contract or contract["kind"] != "agreement" or contract["status"] != "signed":
            return result
        if not visible_document(contract, at):
            return result

        result.terms = contract_terms(contract["text"])
        result.answer["agreement"] = self.agreement(result, scope, contract)
        result.answer["price"] = self.price(result, scope)
        result.answer["approval"] = self.approval(result, scope)
        result.answer["followup"] = self.followup(result, scope)
        result.answer["next"] = self.next_step(result, scope)
        if explain:
            self.rejected_documents(result, scope)
        return result

    def agreement(self, result, scope, contract):
        terms, at = result.terms, result.at
        candidates = self.snapshot.rows(
            "documents", **scope, parent=contract["id"], kind="amendment", status="signed", at=at,
        )
        series = {}
        for amendment in candidates:
            if visible_document(amendment, at):
                key = amendment.get("series") or amendment_series(amendment["text"])
                if not key:
                    raise ValueError("A signed amendment is missing its series")
                current = series.get(key)
                if current is None or latest((amendment, current)) is amendment:
                    series[key] = amendment

        original = charges(contract["text"])["fleet"]
        current = original
        if result.explain:
            booking = next((line for line in contract["text"].splitlines() if line.casefold().startswith("write to ")), "")
            result.cite("agreement", contract, "Signed agreement", f"Schedule {terms['lot']} and its booking terms.",
                        booking.split(". Only", 1)[0])
        for key, amendment in sorted(series.items()):
            rent = charges(amendment["text"])
            current += rent.get("standby vehicles", 0) - rent.get("service credit", 0)
            if result.explain:
                result.cite("agreement", amendment, f"Signed amendment {key}", "Latest signed copy already in effect.",
                            charge_excerpt(amendment["text"], {"standby vehicles", "service credit"}))

        return {
            "source": contract["id"], "riders": sorted(row["id"] for row in series.values()),
            "lot": terms["lot"], "desk": terms["desk"], "cutoff": format_time(terms["cutoff"]),
            "original": original, "current": current,
        }

    def price(self, result, scope):
        terms, at = result.terms, result.at
        agreement = result.answer["agreement"]
        delivered_offers = {}
        for letter in self.snapshot.rows("mail", **scope, delivery="received", at=at):
            if not same_email(letter["sender"], terms["supplier"]):
                continue
            for quote_id in letter["files"]:
                previous = delivered_offers.get(quote_id)
                if previous is None or latest((letter, previous)) is letter:
                    delivered_offers[quote_id] = letter
        quotes = self.snapshot.rows(
            "documents", **scope, parent=agreement["source"], lot=terms["lot"],
            kind="quotation", status="issued", at=at,
        )
        quote = max(
            (d for d in quotes if d["id"] in delivered_offers and visible_document(d, at)),
            key=lambda d: (d["revision"], d["at"], d["id"]), default=None,
        )
        if quote is None:
            return None

        letter = delivered_offers[quote["id"]]
        lines = charges(quote["text"])
        annual = lines["fleet"] + lines.get("dispatch", 0)
        current = agreement["current"]
        increase = annual - current
        if result.explain:
            claim = FLEET_CLAIM.match(letter["body"].lstrip()) if letter["files"] == [quote["id"]] else None
            fleet_increase = lines["fleet"] - current
            result.financials = {
                "original": agreement["original"], "current": current, "quoted_fleet": lines["fleet"],
                "fleet_increase": fleet_increase, "fleet_bps": basis_points(fleet_increase, current),
                "mandatory_dispatch": lines.get("dispatch", 0), "recurring": annual,
                "recurring_increase": increase, "recurring_bps": basis_points(increase, current),
                "one_time": lines.get("mobilisation", 0), "year_one": annual + lines.get("mobilisation", 0),
                "supplier_claim": claim[0] if claim else None,
            }
            result.cite("price", quote, f"Eligible quote revision {quote['revision']}",
                        "Fleet and mandatory dispatch recur. Mobilisation is charged once.",
                        charge_excerpt(quote["text"], {"fleet", "dispatch", "mobilisation"}))
            result.cite("mail", letter, "Supplier's qualifying email",
                        "Received from the supplier named in the signed agreement.", claim[0] if claim else None)
        return {
            "quote": quote["id"], "letter": letter["id"], "annual": annual,
            "increase": increase, "bps": basis_points(increase, current),
            "year_one": annual + lines.get("mobilisation", 0),
        }

    def approval(self, result, scope):
        at, task = result.at, result.task
        policy = latest(self.snapshot.rows("policy", **scope, at=at))
        if policy is None:
            return None

        price = result.answer["price"]
        instruction = latest(self.snapshot.rows("chat", **scope, link=task["id"], writer=policy["vp"], at=at))
        paused = bool(instruction and instruction["text"].startswith("Pause supplier contact"))
        vp = finance = None
        over_limit = cleared = False
        if price:
            current = result.answer["agreement"]["current"]
            over_limit = (
                price["increase"] * 10_000 > policy["max_bps"] * current
                or price["year_one"] > policy["year_one_limit"]
            )
            votes = self.snapshot.rows("signoffs", **scope, quote=price["quote"], at=at)
            vp = latest(vote for vote in votes if vote["by"] == policy["vp"])
            finance = latest(vote for vote in votes if vote["by"] == policy["finance"])
            allowed_vp = {"exception"} if over_limit else {"approved", "exception"}
            cleared = bool(vp and vp["decision"] in allowed_vp and finance and finance["decision"] == "cleared")

        result.cite("approval", policy, "Current approval policy",
                    "The named Finance and VP sign-offs must apply to the exact quote.")
        if vp:
            result.cite("approval", vp, "VP sign-off", f"Decision on this quote: {vp['decision']}.")
        if finance:
            result.cite("approval", finance, "Finance sign-off", f"Decision on this quote: {finance['decision']}.")
        if instruction:
            disposition = "Supplier contact is paused." if paused else "No supplier-contact pause is in effect."
            result.cite("chat", instruction, "Latest VP instruction", disposition)
        return {
            "instruction": record_id(instruction), "paused": paused, "policy": policy["id"],
            "vp": record_id(vp), "finance": record_id(finance), "over_limit": over_limit,
            "cleared": cleared,
        }

    def followup(self, result, scope):
        task, at, terms = result.task, result.at, result.terms
        handoffs = self.snapshot.rows("handoffs", **scope, task=task["id"], status="accepted", at=at)
        handoff = latest(handoffs)
        owner_id = handoff["to"] if handoff else task["owner"]
        result.owner = self.staff(scope["org"], owner_id)

        receipt = None
        rejected = {}
        mail = self.snapshot.rows("mail", **scope, at=at)
        for event in sorted(mail, key=lambda row: (row["at"], row["id"])):
            if not event["body"].startswith(("HOLD ", "STATUS ")):
                continue
            reason = self.rejection_reason(result, event, handoffs)
            if reason:
                if result.explain:
                    rejected[reason] = event
            elif receipt is None:
                receipt = event
                if not result.explain:
                    break

        if receipt:
            state = "kept" if receipt["at"] <= task["due"] else "late"
        elif at >= terms["cutoff"]:
            state = "expired"
        elif at <= task["due"]:
            state = "open"
        else:
            state = "overdue"

        if result.explain:
            result.cite("handoff", handoff, "Accepted handoff", "This transfer establishes the current owner.")
            if receipt:
                result.cite("delivery", receipt, "Booking desk delivery",
                            "The exact capacity request reached the booking desk before the cutoff.",
                            receipt["body"].partition("\n")[0][:180])
            misleading = latest(row for row in self.snapshot.rows("chat", **scope, at=at)
                                if row["link"] != task["id"] and row["text"].casefold().startswith("done"))
            if misleading:
                comparison = re.match(r"Done\.\s+[^.\n]*\bcomparison\b[^.\n]*\.?", misleading["text"], re.IGNORECASE)
                result.cite("rejected", misleading, "‘Done’ refers to another task",
                            "The analyst’s update refers to the cost comparison task. Only a qualifying delivery completes the reservation task."
                            if comparison else "The update refers to another task. The reservation requires a qualifying delivery.",
                            comparison[0][:200] if comparison else misleading["text"].partition(".")[0][:40])
            for reason, event in rejected.items():
                result.cite("rejected", event, "Mail did not establish the hold", reason,
                            event["body"].partition("\n")[0][:180])
        return {
            "owner": owner_id, "handoff": record_id(handoff), "due": format_time(task["due"]),
            "state": state, "receipt": record_id(receipt),
        }

    def rejection_reason(self, result, event, handoffs):
        task, terms, sent = result.task, result.terms, event["at"]
        if not task["at"] <= sent < terms["cutoff"]:
            return "The message is outside the booking window. Delivery at the cutoff is too late."
        if not same_email(event["to"], terms["desk"]):
            return "The message went to a different address than the booking desk in the signed agreement."
        if not event["body"].startswith(f"HOLD {terms['lot']} / "):
            return "The first line is missing the exact HOLD instruction and schedule required by the agreement."
        if event["delivery"] != "delivered":
            return f"Mail is marked {event['delivery']}. The booking desk needs a delivered request."
        then_handoff = latest(row for row in handoffs if row["at"] <= sent)
        then_owner = self.staff(task["org"], then_handoff["to"] if then_handoff else task["owner"])
        if not any(person and same_email(event["sender"], person["email"]) for person in (then_owner, result.viewer)):
            return "The sender was neither the assigned buyer at delivery time nor the procurement lead."
        return None

    def rejected_documents(self, result, scope):
        agreement = result.answer["agreement"]
        price = result.answer["price"] or {}
        chosen = {agreement["source"], *agreement["riders"], price.get("quote")}
        alternatives = self.snapshot.rows("documents", **scope, parent=agreement["source"], at=result.at)
        supplier_files = {file_id for mail in self.snapshot.rows("mail", **scope, delivery="received", at=result.at)
                          if same_email(mail["sender"], result.terms["supplier"]) for file_id in mail["files"]}
        reasons = {}
        for doc in alternatives:
            if doc["id"] in chosen or not visible_document(doc, result.at):
                continue
            if doc["kind"] == "amendment":
                reason = ("The amendment is unsigned." if doc["status"] != "signed"
                          else "A later signed, effective copy of this amendment series applies.")
            elif doc["kind"] == "quotation":
                if doc["lot"] != agreement["lot"]:
                    reason = "The quote is for a different schedule."
                elif doc["status"] != "issued":
                    reason = "The quote is a draft and was never issued."
                elif doc["id"] not in supplier_files:
                    reason = "No received email from the authorised supplier carried this quote."
                else:
                    reason = "A more recent eligible quote takes precedence."
            else:
                continue
            previous = reasons.get(reason)
            reasons[reason] = latest((previous, doc)) if previous else doc
        for reason, doc in reasons.items():
            revision = f" revision {doc['revision']}" if doc.get("revision") is not None else ""
            result.cite("rejected", doc, f"{doc['kind'].capitalize()}{revision}", reason)

    def next_step(self, result, scope):
        answer, task = result.answer, result.task
        followup, approval = answer["followup"], answer["approval"] or {}
        state = followup["state"]
        if followup["receipt"]:
            action = "closed"
        elif state == "expired":
            action = "escalate"
        elif approval.get("paused"):
            action = "pause_contact"
        elif approval.get("cleared"):
            action = "review_price"
        else:
            action = "request_hold"

        ledger = latest(self.snapshot.rows("reminders", **scope, task=task["id"], at=result.at))
        live = ledger if ledger and ledger["status"] == "open" else None
        if action in {"closed", "escalate"}:
            ring = None
            reminder = "cancel" if live else "none"
        else:
            ring = task["due"] - FIFTEEN_MINUTES
            if live is None:
                reminder = "create"
            elif live["owner"] == followup["owner"] and live["due"] == ring:
                reminder = "keep"
            else:
                reminder = "replace"
        if ledger:
            result.cite("reminder", ledger, "Recorded reminder", f"Recorded as {ledger['status']}.")
        return {
            "action": action, "reminder": reminder, "ledger": record_id(ledger),
            "ring": format_time(ring) if ring is not None else None,
        }
