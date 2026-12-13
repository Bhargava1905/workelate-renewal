"use strict";

const byId = (id) => document.getElementById(id);
const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", maximumFractionDigits: 0,
});
const dateLabel = new Intl.DateTimeFormat("en-IN", {
  day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
});
const actions = {
  closed: "Close the follow-up",
  escalate: "Escalate the missed hold",
  pause_contact: "Pause supplier contact",
  review_price: "Review the cleared price",
  request_hold: "Request a capacity hold",
};
const reminders = {
  create: "Create reminder",
  keep: "Keep existing reminder",
  replace: "Replace reminder",
  cancel: "Cancel reminder",
  none: "No reminder action",
};

let state;
let activeRequest;
let generation = 0;
let duplicateRequest;

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function money(value) {
  return typeof value === "number" ? rupees.format(value) : "Unavailable";
}

function rate(bps) {
  return `${(bps / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 })}%`;
}

function remaining(seconds) {
  if (seconds === 0) return "Cutoff reached";
  const parts = [];
  if (seconds >= 3600) parts.push(`${Math.floor(seconds / 3600)} hr`);
  if (seconds >= 60) parts.push(`${Math.floor(seconds / 60) % 60} min`);
  if (seconds < 3600 && seconds % 60 > 0) parts.push(`${seconds % 60} sec`);
  return `${parts.join(" ")} left`;
}

function timePart(iso) {
  return iso?.match(/T(\d{2}:\d{2})/)?.[1] ?? "";
}

function clock(iso) {
  const value = timePart(iso);
  if (!value) return "—";
  const [hour, minute] = value.split(":");
  const number = Number(hour);
  return `${number % 12 || 12}:${minute} ${number < 12 ? "AM" : "PM"}`;
}

function date(iso) {
  const parsed = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) ? "" : dateLabel.format(parsed);
}

function timelineTime(iso, selectedDate) {
  const day = iso?.slice(0, 10);
  return day && day !== selectedDate ? `${date(day)} · ${clock(iso)}` : clock(iso);
}

function niceLabel(key) {
  const text = String(key ?? "").replaceAll("_", " ");
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

function empty(label) {
  return element("p", "empty", label);
}

function metrics(items) {
  const list = element("dl", "metrics");
  for (const [key, value] of items) {
    if (value === null || value === undefined || value === "") continue;
    const pair = element("div");
    pair.append(element("dt", "", key), element("dd", "", value));
    list.append(pair);
  }
  return list;
}

function renderBriefing(result) {
  const { followup, approval, price, next } = result.answer;
  const panel = byId("briefing");
  const timing = element("div", "brief-timing");
  const headline = element("div", "brief-headline");
  const held = Boolean(followup?.receipt);
  const status = held ? "Buses reserved under a capacity hold"
    : followup?.state === "expired" ? "Booking window closed without a hold"
    : followup ? "Buses not yet reserved" : "Capacity status unavailable";
  const approvalLabel = price ? (approval?.cleared ? "Approved for review" : "Not approved") : "No eligible quote";
  const owner = result.owner_name || followup?.owner || "Unavailable";
  const followupLabel = {
    open: "Booking request outstanding",
    overdue: `Follow-up overdue · promised by ${clock(followup?.due)} IST`,
    expired: "No qualifying delivery reached the booking desk",
    kept: "Booking request delivered on time",
    late: "Booking request delivered after the promise and before the cutoff",
  };
  headline.append(element("h2", "", status));
  if (followup) headline.append(element("p", "", followupLabel[followup.state]));
  if (held && result.hold_until) {
    headline.append(element("p", "", `Held until ${date(result.hold_until.slice(0, 10))}, ${clock(result.hold_until)} IST.`));
  }
  timing.append(headline);
  if (result.deadline) {
    const countdown = element("div", `countdown${result.deadline.remaining_seconds === 0 ? " cutoff-reached" : ""}`);
    countdown.append(element("p", "countdown-label", `Booking cutoff · ${clock(result.deadline.cutoff)} IST`),
      element("strong", "countdown-value", remaining(result.deadline.remaining_seconds)));
    timing.append(countdown);
  }
  const action = element("div", "brief-action");
  action.append(element("h3", "", next?.action ? actions[next.action] : "Next step unavailable"),
    element("p", "", result.recommendation));
  panel.replaceChildren(timing, metrics([["Follow-up owner", owner], ["Renewal price", approvalLabel]]), action);
}

function renderPricing(result) {
  const panel = byId("pricing");
  const figures = result.financials;
  panel.replaceChildren();
  if (!figures) {
    panel.append(empty("No eligible quote is visible at this time."));
    return;
  }
  const change = (amount, bps) => `${money(amount)} (${rate(bps)})`;
  const claim = figures.supplier_claim ? `The supplier wrote “${figures.supplier_claim}” ` : "";
  const explanation = claim + `The fleet charge alone changes the current annual cost by ${rate(figures.fleet_bps)}. `
    + `Required dispatch adds ${money(figures.mandatory_dispatch)} per year, bringing the actual recurring change `
    + `to ${rate(figures.recurring_bps)}. Mobilisation adds ${money(figures.one_time)} once in the first year.`;
  panel.append(element("p", "price-explanation", explanation));
  panel.append(metrics([
    ["Original annual cost", money(figures.original)],
    ["Current annual cost", money(figures.current)],
    ["Quoted fleet per year", money(figures.quoted_fleet)],
    ["Fleet-only change", change(figures.fleet_increase, figures.fleet_bps)],
    ["Mandatory dispatch per year", money(figures.mandatory_dispatch)],
    ["Proposed recurring cost", money(figures.recurring)],
    ["Actual recurring change", change(figures.recurring_increase, figures.recurring_bps)],
    ["One-time mobilisation", money(figures.one_time)],
    ["First-year cost", money(figures.year_one)],
  ]));
}

function renderAction(result) {
  byId("action-panel").hidden = !result.reminder && !result.draft;
  const reminder = byId("reminder");
  reminder.replaceChildren();
  if (result.reminder) {
    const entry = result.reminder;
    const box = element("div", "proposal-box");
    box.append(element("h3", "", reminders[entry.action] ?? niceLabel(entry.action)));
    if (entry.ring) {
      const owner = entry.owner ? `${entry.owner} · ` : "";
      const suffix = entry.overdue ? " · time has passed" : "";
      box.append(element("p", "", `${owner}${clock(entry.ring)} IST${suffix}`));
    } else if (entry.owner) {
      box.append(element("p", "", `Recorded owner: ${entry.owner}`));
    }
    box.append(element("p", "reminder-body", entry.message));
    if (entry.ledger) box.append(element("code", "source-ref", entry.ledger));
    reminder.append(box);
  }

  const draft = byId("draft");
  draft.replaceChildren();
  if (result.draft) {
    const box = element("div", "proposal-box draft-box");
    box.append(element("h3", "", "Supplier draft"));
    box.append(element("p", "address", `To ${result.draft.to}`));
    if (result.draft.subject) box.append(element("p", "", result.draft.subject));
    if (result.draft.body) box.append(element("p", "draft-body", result.draft.body));
    draft.append(box);
  }
}

function renderAgreement(result) {
  const { agreement, price, approval, followup } = result.answer ?? {};
  const content = byId("agreement");
  content.replaceChildren();
  if (agreement) {
    content.append(element("h3", "section-subheading", "Signed agreement"));
    content.append(metrics([
      ["Schedule", agreement.lot], ["Booking desk", agreement.desk],
      ["Contract ID", agreement.source], ["Amendments", agreement.riders?.join(", ")],
      ["Delivery receipt", followup?.receipt],
    ]));
  }
  if (price || approval) {
    content.append(element("h3", "section-subheading", "Quote and approval register"));
    content.append(metrics([
      ["Quote ID", price?.quote], ["Supplier mail", price?.letter],
      ["Finance sign-off", approval ? approval.finance || "None recorded" : null],
      ["VP sign-off", approval ? approval.vp || "None recorded" : null],
      ["Policy", approval?.policy],
      ["Limits", approval && price ? approval.over_limit ? "Limit exceeded" : "Within policy limits" : null],
      ["Supplier contact", approval ? approval.paused ? "Paused" : "No pause in effect" : null],
      ["VP instruction", approval?.instruction],
    ]));
  }
  if (!content.childElementCount) content.append(empty("No agreement or approval details are available."));
}

function renderChanges(result) {
  const changes = byId("changes");
  changes.replaceChildren();
  byId("comparison").textContent = result.compare_to ? `Since ${clock(result.compare_to)}` : "";
  const items = result.changes ?? [];
  if (!items.length) {
    changes.append(empty(result.compare_to ? "No decision changes in this interval." : "Enter a later time to compare decisions."));
    return;
  }
  for (const item of items) {
    const change = element("article", "change");
    const transition = element("p");
    transition.append(`${item.before ?? "Unavailable"} → `, element("strong", "", item.after ?? "Unavailable"));
    change.append(element("h3", "", niceLabel(item.field)), transition);
    changes.append(change);
  }
}

function renderRecords(target, records, selectedDate, message) {
  target.replaceChildren();
  if (!records?.length) {
    target.append(empty(message));
    return;
  }
  for (const item of records) {
    const record = element("article", "record");
    const meta = element("div", "record-meta");
    if (item.kind) meta.append(element("span", "record-kind", niceLabel(item.kind)));
    if (item.at) meta.append(element("time", "", timelineTime(item.at, selectedDate)));
    if (item.is_new) meta.append(element("span", "record-kind", "New at this step"));
    if (meta.childElementCount) record.append(meta);
    if (item.title) record.append(element("h3", "", item.title));
    if (item.excerpt) record.append(element("blockquote", "record-excerpt", item.excerpt));
    if (item.detail) record.append(element("p", "record-detail", item.detail));
    if (item.source_id) record.append(element("code", "source-ref", item.source_id));
    target.append(record);
  }
  target.scrollTop = 0;
}

function caseHeader(result) {
  const meta = result.case ?? {};
  const buses = meta.quantity ? `the ${meta.quantity} buses` : "the buses";
  byId("case-title").textContent = result.denied ? "Renewal replay" : `Are ${buses} booked?`;
  byId("case-context").textContent = result.denied ? "" : meta.title || "";
  byId("case-date").textContent = [date(meta.date), meta.viewer && `Viewing as ${meta.viewer}`].filter(Boolean).join(" · ");
  byId("clock").textContent = clock(result.at);
  byId("custom-time").value = timePart(result.at);
  byId("custom-time").disabled = !meta.date;
  byId("custom-submit").disabled = !meta.date;
}

function renderState(result) {
  caseHeader(result);
  byId("load-status").textContent = `Showing the case at ${clock(result.at)} IST`;
  byId("denied-panel").hidden = !result.denied;
  if (result.denied) return;

  renderBriefing(result);
  renderPricing(result);
  renderAction(result);
  renderAgreement(result);
  renderChanges(result);
  const evidence = result.evidence ?? [];
  const rejected = evidence.filter((item) => item.kind === "rejected");
  renderRecords(byId("evidence"), evidence.filter((item) => item.kind !== "rejected"),
    result.case?.date, "No source records contributed to this decision.");
  byId("rejected-panel").hidden = rejected.length === 0;
  renderRecords(byId("rejected"), rejected, result.case?.date, "");
  const timeline = [...(result.timeline ?? [])].sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""));
  byId("timeline-count").textContent = timeline.length ? `${timeline.length} visible` : "";
  renderRecords(byId("timeline"), timeline, result.case?.date, "No case records are visible at this time.");
  byId("duplicate-button").disabled = !result.answer?.followup?.handoff;
  if (!result.answer?.followup?.handoff) {
    byId("duplicate-result").textContent = "Choose a time after an accepted handoff to run this check.";
  }
  byId("case-content").hidden = false;
}

async function api(path, signal) {
  const response = await fetch(path, { signal, headers: { Accept: "application/json" } });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "The request failed.");
  return payload;
}

function resetResult() {
  byId("case-content").hidden = true;
  byId("denied-panel").hidden = true;
  byId("error-panel").hidden = true;
  for (const id of ["briefing", "pricing", "reminder", "draft", "agreement", "changes", "timeline", "evidence", "rejected", "duplicate-result"]) {
    byId(id).replaceChildren();
  }
  byId("duplicate-button").disabled = true;
}

async function loadReplay(at) {
  const requestId = ++generation;
  activeRequest?.abort();
  duplicateRequest?.abort();
  activeRequest = new AbortController();
  resetResult();
  const params = new URLSearchParams();
  if (at) {
    params.set("at", at);
    if (state?.at && !state.denied && state.at < at) params.set("compare_to", state.at);
    byId("clock").textContent = clock(at);
  }
  byId("load-status").textContent = at ? `Evaluating the case at ${clock(at)} IST…` : "Loading the case…";
  try {
    const query = params.toString();
    const result = await api(query ? `/api/replay?${query}` : "/api/replay", activeRequest.signal);
    if (requestId !== generation) return;
    state = result;
    renderState(result);
  } catch (error) {
    if (requestId !== generation || error.name === "AbortError") return;
    byId("case-context").textContent = "";
    byId("case-title").textContent = "Renewal replay";
    byId("load-status").textContent = "";
    byId("error-panel").textContent = error.message || "The replay could not be loaded.";
    byId("error-panel").hidden = false;
  }
}

byId("clock-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const value = byId("custom-time").value;
  const caseDate = state?.case?.date;
  if (caseDate && value) loadReplay(`${caseDate}T${value}+05:30`);
});

byId("duplicate-button").addEventListener("click", async () => {
  const requestId = generation;
  const target = byId("duplicate-result");
  const button = byId("duplicate-button");
  button.disabled = true;
  target.textContent = "Replaying the handoff…";
  duplicateRequest = new AbortController();
  try {
    const query = new URLSearchParams({ at: state.at });
    const result = await api(`/api/duplicate?${query}`, duplicateRequest.signal);
    if (requestId !== generation) return;
    const count = result.visible_reminders;
    const passed = result.same_decision && result.stored_events === 1 && result.ledger_unchanged
      && result.previous_visible_reminders === count && count <= 1;
    const title = passed ? `${count === 1 ? "One" : "No"} reminder preview` : "Duplicate checks differ";
    const outcome = result.reminder_action ? reminders[result.reminder_action] : null;
    const summary = [
      `${result.identical_events ?? 0} replayed event attempts`,
      typeof result.stored_events === "number" ? `${result.stored_events} stored event` : null,
      `${result.previous_visible_reminders} → ${count} visible reminder previews`,
      result.owner_name,
      outcome,
    ].filter(Boolean).join(" · ");
    target.replaceChildren(element("strong", "", title), element("p", "", summary));
    if (result.ledger_unchanged) target.append(element("p", "", "Recorded reminder history is unchanged."));
    if (result.event_id) target.append(element("code", "source-ref", result.event_id));
  } catch (error) {
    if (requestId === generation && error.name !== "AbortError") target.textContent = error.message;
  } finally {
    if (requestId === generation) button.disabled = !state?.answer?.followup?.handoff;
  }
});

loadReplay();
