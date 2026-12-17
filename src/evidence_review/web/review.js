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

// These summaries apply only to the fixed public examples. Live runs show their own verdicts.
const papers = {
  stat6: {
    label: "Ptarmigan-1 · STAT6",
    answer: "No. The crystal structure shows AK-1690 bound to STAT6. Ptarmigan-1 predicts that the top-ranked patent compounds bind in the SH2 domain. The study reports no crystal structure for that series.",
    citations: ["ptarmigan-pfizer-sh2", "pdb-9big"],
  },
  menin: {
    label: "Regulome · Menin",
    answer: "No. With both compounds, Menin decreased on chromatin and increased in the nucleoplasm. That pattern supports redistribution. The two measurements alone cannot establish degradation.",
    citations: ["regulome-m1121-nucleoplasm"],
  },
  erk: {
    label: "decryptM · ERK",
    answer: "Neither compound showed a detectable ERK interaction in this Kinobeads comparison. The cellular phosphorylation results alone cannot establish direct binding.",
    citations: ["decryptm-afatinib-erk-binding"],
  },
};

function toggleSteps(open) {
  byId("steps").hidden = !open;
  byId("toggle-steps").setAttribute("aria-expanded", String(open));
}

byId("toggle-steps").addEventListener("click", () => toggleSteps(byId("steps").hidden));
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
  byId("toggle-steps").textContent = "Review process · " + savedSteps.length + " steps";
  toggleSteps(false);
  savedSteps.forEach((step, index) => appendStep(step, index === 0));
}

function showStep(position) {
  replayPosition = position;
  const step = savedSteps[position];
  const previous = savedSteps[position - 1];
  const content = byId("step-content");
  content.replaceChildren();
  byId("step-title").textContent = step.title;
  // Keep the proposed claim beside its verdict, including when the ledger stops it before model review.
  const isVerdict = step.title.startsWith("Verification") && previous?.title === "Proposed claim";
  byId("step-title").classList.toggle("held", step.title.startsWith("Verification · Held"));
  if (isVerdict) {
    content.append(element("blockquote", previous.detail));
  }
  content.append(element("p", step.detail, "step-detail"));
  const records = element("div", "", "step-records");
  const showCitations = isVerdict && !step.evidence.length && previous.evidence.length > 0;
  if (showCitations) content.append(element("p", "Citations in the proposed claim", "eyebrow"));
  for (const record of showCitations ? previous.evidence : step.evidence) records.append(observation(record));
  content.append(records);
  byId("step-progress").max = savedSteps.length;
  byId("step-progress").value = position + 1;
  byId("step-number").textContent = "Step " + (position + 1) + " of " + savedSteps.length;
  byId("previous-step").disabled = position === 0;
  byId("next-step").textContent = position === savedSteps.length - 1 ? "Finish" : "Next step";
  byId("step-title").parentElement.scrollTop = 0;
}

const walkthrough = byId("walkthrough");
byId("replay").addEventListener("click", () => {
  showStep(0);
  walkthrough.showModal();
});
byId("close-replay").addEventListener("click", () => walkthrough.close());
byId("previous-step").addEventListener("click", () => showStep(replayPosition - 1));
byId("next-step").addEventListener("click", () => {
  if (replayPosition + 1 === savedSteps.length) walkthrough.close();
  else showStep(replayPosition + 1);
});

function render(report, paper) {
  byId("mode").textContent = report.mode;
  byId("step-mode").textContent = report.mode;
  byId("case-name").textContent = report.request.protein + "  /  " + report.request.compounds.join("  ·  ");
  byId("title").textContent = report.request.question;
  byId("dataset").textContent = report.dataset + " · Dataset " + report.revision;
  const comparison = byId("comparison");
  comparison.replaceChildren();
  const sources = new Map(report.evidence.map((record) => [record.evidence_id, record]));
  const answer = byId("answer");
  answer.replaceChildren();
  answer.hidden = !paper;
  if (paper) {
    answer.append(element("p", paper.answer));
    for (const id of paper.citations) answer.append(sourceLink(sources.get(id)));
  }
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
    card.append(element("h3", "Retrieved evidence"));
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

const reviewForm = byId("review-form");
const submitButton = reviewForm.querySelector("button");
let deferredSelection = null;

reviewForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = new FormData(reviewForm);
  submitButton.disabled = true;
  for (const option of byId("examples").children) {
    option.disabled = true;
    option.removeAttribute("aria-pressed");
  }
  byId("answer").hidden = true;
  savedSteps = [];
  toggleSteps(true);
  byId("toggle-steps").textContent = "Review process";
  byId("steps").replaceChildren();
  byId("comparison").replaceChildren();
  byId("gaps").hidden = true;
  byId("replay").hidden = true;
  byId("mode").textContent = "Live review";
  byId("title").textContent = fields.get("question");
  byId("dataset").textContent = "";
  byId("message").textContent = "Running review…";
  try {
    const compounds = [fields.get("compound"), fields.get("second")].map((value) => value.trim()).filter(Boolean);
    const report = await streamReview({compounds, protein: fields.get("protein"), question: fields.get("question")});
    savedSteps = report.steps;
    byId("toggle-steps").textContent = "Review process · " + savedSteps.length + " steps";
    byId("replay").hidden = !savedSteps.length;
    render(report);
    byId("message").textContent = "Review complete.";
  } catch (error) {
    byId("message").textContent = error.message;
  } finally {
    submitButton.disabled = false;
    for (const option of byId("examples").children) option.disabled = false;
    deferredSelection?.();
    deferredSelection = null;
  }
});

const examplesReady = readResponse("./examples.json").then((examples) => {
  const menu = byId("examples");
  function selectFromHash() {
    if (submitButton.disabled) {
      deferredSelection = selectFromHash;
      return;
    }
    const fragment = location.hash.slice(1);
    const key = Object.hasOwn(papers, fragment) ? fragment : "stat6";
    const report = examples[key];
    const fields = reviewForm.elements;
    fields.compound.value = report.request.compounds[0];
    fields.second.value = report.request.compounds[1] || "";
    fields.protein.value = report.request.protein;
    fields.question.value = report.request.question;
    for (const option of menu.children) option.setAttribute("aria-pressed", String(option.value === key));
    byId("message").textContent = "";
    render(report, papers[key]);
    showSteps(report);
  }
  for (const [key, paper] of Object.entries(papers)) {
    const button = element("button", paper.label);
    button.value = key;
    button.addEventListener("click", () => {
      history.replaceState(null, "", "#" + key);
      selectFromHash();
    });
    menu.append(button);
  }
  selectFromHash();
  window.addEventListener("hashchange", selectFromHash);
  menu.hidden = false;
}).catch((error) => {
  byId("mode").textContent = "Example unavailable";
  byId("message").textContent = error.message;
});
examplesReady.then(() => readResponse("./api/status")).then(({live}) => {
  byId("live-controls").hidden = !live;
}).catch(() => {});
