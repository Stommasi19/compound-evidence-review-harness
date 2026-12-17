"use strict";

const byId = (id) => document.getElementById(id);
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
};

function sourceLink(record) {
  let url;
  try {
    url = new URL(record.source_url);
  } catch {
    return element("span", record.source_locator);
  }
  if (!["http:", "https:"].includes(url.protocol)) return element("span", record.source_locator);
  const link = element("a", record.source_locator);
  link.href = url.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function observation(record) {
  const entry = element("article", "", "entry");
  entry.append(element("p", record.assay_type.replaceAll("_", " "), "assay"));
  entry.append(element("p", record.observation));
  entry.append(element("p", record.assay_context, "context"));
  entry.append(sourceLink(record));
  return entry;
}

let savedSteps = [];
let replayPosition = 0;

function appendStep(step, open = false) {
  const row = element("li");
  const details = element("details");
  details.open = open;
  details.append(element("summary", step.title), element("p", step.detail, "context"));
  for (const record of step.evidence) details.append(observation(record));
  row.append(details);
  byId("steps").append(row);
}

function showSteps(report) {
  savedSteps = report.steps || [];
  byId("steps").replaceChildren();
  byId("replay").hidden = !savedSteps.length;
  byId("next-step").hidden = true;
  savedSteps.forEach((step, index) => appendStep(step, index === 0));
}

byId("replay").addEventListener("click", () => {
  byId("steps").replaceChildren();
  replayPosition = 0;
  byId("next-step").hidden = false;
  byId("next-step").click();
  byId("next-step").focus();
});

byId("next-step").addEventListener("click", () => {
  appendStep(savedSteps[replayPosition], true);
  replayPosition += 1;
  if (replayPosition === savedSteps.length) {
    byId("next-step").hidden = true;
    byId("replay").focus();
  }
});

function render(report) {
  byId("mode").textContent = report.mode;
  byId("title").textContent = report.request.compounds.join(" / ");
  byId("question").textContent = report.request.question;
  byId("dataset").textContent = report.dataset + " · Dataset " + report.revision;
  const comparison = byId("comparison");
  comparison.replaceChildren();
  const sources = new Map(report.evidence.map((record) => [record.evidence_id, record]));
  for (const compound of report.request.compounds) {
    const card = element("article", "", "card");
    card.append(element("h2", compound));
    const belongsToCompound = (name) => name.toLowerCase() === compound.toLowerCase();
    const decisions = report.decisions.filter(({claim}) => belongsToCompound(claim.compound));
    card.append(element("h3", "Claim review"));
    if (!decisions.length) card.append(element("p", "No assessed claims for this pair.", "quiet"));
    for (const {claim, verdict, publishable} of decisions) {
      const entry = element("div", "", "entry");
      entry.append(element("p", publishable ? "Supported in cited context" : "Held · " + verdict.status,
        publishable ? "supported" : "status"));
      entry.append(element("p", claim.statement));
      const verifier = verdict.fallback_from ? verdict.verifier + " (fallback from " + verdict.fallback_from + ")" : verdict.verifier;
      entry.append(element("p", verdict.reason + " · " + verifier, "context"));
      for (const id of new Set(claim.evidence_ids)) {
        if (sources.has(id)) {
          const reference = element("p", "", "context");
          reference.append(sourceLink(sources.get(id)));
          entry.append(reference);
        }
      }
      card.append(entry);
    }
    card.append(element("h3", "Retrieved assay records"));
    const records = report.evidence.filter((record) => belongsToCompound(record.compound));
    for (const record of records) card.append(observation(record));
    comparison.append(card);
  }
  const gaps = byId("gaps");
  gaps.hidden = !report.gaps.length;
  gaps.replaceChildren(...report.gaps.map((gap) => element("p", gap)));
}

async function readResponse(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Review request failed.");
  }
  return response.json();
}

async function streamReview(body) {
  const response = await fetch("./api/reviews", {
    method: "POST",
    headers: {"Content-Type": "application/json", Accept: "application/x-ndjson"},
    body: JSON.stringify(body)
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Review request failed.");
  }
  if (!response.body) throw new Error("Review stream is unavailable.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let report;
  const onEvent = (line) => {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.type === "step") appendStep(event.step, false);
    if (event.type === "error") throw new Error(event.message);
    if (event.type === "report") report = event.report;
  };
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      const lines = (buffer + chunk.value).split("\n");
      buffer = lines.pop();
      for (const line of lines) onEvent(line);
    }
    onEvent(buffer);
    if (!report) throw new Error("The review stopped before a report was ready.");
    return report;
  } finally {
    await reader.cancel().catch(() => {});
  }
}

byId("review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = new FormData(event.currentTarget);
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  byId("steps").replaceChildren();
  byId("comparison").replaceChildren();
  byId("gaps").hidden = true;
  byId("replay").hidden = true;
  byId("next-step").hidden = true;
  byId("mode").textContent = "Live review";
  byId("title").textContent = "Review in progress";
  byId("question").textContent = fields.get("question");
  byId("dataset").textContent = "";
  byId("message").textContent = "Running review…";
  try {
    const compounds = [fields.get("compound"), fields.get("second")].map((value) => value.trim()).filter(Boolean);
    const report = await streamReview({compounds, protein: fields.get("protein"), question: fields.get("question")});
    savedSteps = report.steps;
    byId("replay").hidden = !savedSteps.length;
    render(report);
    byId("message").textContent = "Review complete.";
  } catch (error) {
    byId("title").textContent = "Review failed";
    byId("message").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

const examplesReady = readResponse("./demo.json").catch(() => readResponse("./api/demo")).then((report) => {
  render(report);
  showSteps(report);
}).catch((error) => {
  byId("mode").textContent = "Example unavailable";
  byId("message").textContent = error.message;
});
examplesReady.then(() => readResponse("./api/status")).then(({live}) => {
  byId("live-controls").hidden = !live;
}).catch(() => {});
