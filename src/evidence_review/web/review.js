"use strict";

const byId = (id) => document.getElementById(id);
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
};

function sourceLink(record) {
  const link = element("a", record.source_locator);
  const url = new URL(record.source_url);
  if (["http:", "https:"].includes(url.protocol)) link.href = url.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function render(report) {
  byId("mode").textContent = report.mode;
  byId("title").textContent = report.request.compounds.join(" / ");
  byId("question").textContent = report.request.question;
  byId("dataset").textContent = report.dataset + " · Dataset " + report.revision;
  const comparison = byId("comparison");
  comparison.replaceChildren();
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
      card.append(entry);
    }
    card.append(element("h3", "Retrieved assay records"));
    const records = report.evidence.filter((record) => belongsToCompound(record.compound));
    for (const record of records) {
      const entry = element("div", "", "entry");
      entry.append(element("p", record.observation));
      entry.append(element("p", record.assay_context, "context"));
      entry.append(sourceLink(record));
      card.append(entry);
    }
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

byId("review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = new FormData(event.currentTarget);
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  byId("message").textContent = "Running review…";
  try {
    const compounds = [fields.get("compound"), fields.get("second")].map((value) => value.trim()).filter(Boolean);
    render(await readResponse("./api/reviews", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({compounds, protein: fields.get("protein"), question: fields.get("question")})
    }));
    byId("message").textContent = "Review complete.";
  } catch (error) {
    byId("message").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

readResponse("./demo.json").catch(() => readResponse("./api/demo")).then(render).catch((error) => {
  byId("mode").textContent = "Example unavailable";
  byId("message").textContent = error.message;
});
readResponse("./api/status").then(({live}) => {
  byId("live-controls").hidden = !live;
}).catch(() => {});
