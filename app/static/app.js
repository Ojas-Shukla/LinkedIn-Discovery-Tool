const postList = document.querySelector("#post-list");
const form = document.querySelector("#discovery-form");
const resultsSection = document.querySelector("#results");
let latestResults = null;

function addPostRow() {
  if (postList.children.length >= 5) return;
  const row = document.createElement("div");
  row.className = "post-row";
  row.innerHTML = `
    <input class="post-url" type="url" placeholder="https://www.linkedin.com/posts/..." aria-label="LinkedIn post URL" required>
    <input class="post-author" type="text" placeholder="Post author" aria-label="Post author">
    <input class="post-date" type="text" placeholder="Date" aria-label="Post date">
    <input class="post-snippet-input" type="text" placeholder="Short snippet (optional)" aria-label="Post snippet">
    <button class="remove-post" type="button" aria-label="Remove post">×</button>`;
  row.querySelector(".remove-post").addEventListener("click", () => {
    row.remove();
    if (!postList.children.length) addPostRow();
    updateAddButton();
  });
  postList.append(row);
  updateAddButton();
}

function updateAddButton() {
  document.querySelector("#add-post").disabled = postList.children.length >= 5;
}

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function personCard(person, posts) {
  const trace = (person.post_urls || []).map((url) => {
    const index = posts.findIndex((post) => post.url === url);
    const label = index >= 0 ? `Post ${index + 1}` : "Source post";
    return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  }).join(", ");
  const details = [person.role, person.organisation].filter(Boolean).join(" · ");
  return `<article class="person-card">
    <div class="person-top">
      <div>
        <a class="person-name" href="${escapeHtml(person.profile_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(person.name)}</a>
        ${details ? `<p class="role">${escapeHtml(details)}</p>` : ""}
        ${person.location ? `<span class="location">${escapeHtml(person.location)}</span>` : ""}
      </div>
      <span class="score">${person.relevance_score}/100</span>
    </div>
    <p class="explanation">${escapeHtml(person.explanation)}</p>
    ${trace ? `<div class="trace">Commented on: ${trace}</div>` : ""}
  </article>`;
}

function renderResults(data) {
  latestResults = data;
  resultsSection.classList.remove("hidden");
  document.querySelector("#method").textContent = `Ranking: ${data.ranking_method}`;
  document.querySelector("#result-notice").textContent = data.notice;
  document.querySelector("#summary").innerHTML = `
    <div class="summary"><b>${data.posts.length}</b><span>source posts</span></div>
    <div class="summary"><b>${data.commenters.length}</b><span>unique commenters</span></div>
    <div class="summary"><b>${data.commenters.reduce((sum, item) => sum + item.post_urls.length, 0)}</b><span>post-to-commenter links</span></div>`;
  document.querySelector("#commenter-count").textContent = `${data.commenters.length} people`;
  document.querySelector("#post-count").textContent = `${data.posts.length} posts`;
  document.querySelector("#commenters").innerHTML = data.commenters.length
    ? data.commenters.map((person) => personCard(person, data.posts)).join("")
    : '<div class="post-card post-meta">No commenter profiles were returned for these posts.</div>';
  document.querySelector("#posts").innerHTML = data.posts.map((post, index) => `
    <article class="post-card">
      <a href="${escapeHtml(post.url)}" target="_blank" rel="noopener noreferrer">Open LinkedIn post ${index + 1} ↗</a>
      <p class="post-meta">${escapeHtml([post.author, post.date].filter(Boolean).join(" · ") || "Author/date not supplied")} · ${post.commenter_count} commenters</p>
      ${post.snippet ? `<p class="post-snippet">${escapeHtml(post.snippet)}</p>` : ""}
    </article>`).join("");

  const profileArea = document.querySelector("#supplemental-area");
  profileArea.classList.toggle("hidden", !data.supplemental_profiles.length);
  document.querySelector("#profile-count").textContent = `${data.supplemental_profiles.length} profiles`;
  document.querySelector("#profiles").innerHTML = data.supplemental_profiles
    .map((person) => personCard(person, [])).join("");
  resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.querySelector("#run-button");
  const message = document.querySelector("#form-message");
  const posts = [...postList.querySelectorAll(".post-row")].map((row) => ({
    url: row.querySelector(".post-url").value.trim(),
    author: row.querySelector(".post-author").value.trim(),
    date: row.querySelector(".post-date").value.trim(),
    snippet: row.querySelector(".post-snippet-input").value.trim(),
  }));
  button.disabled = true;
  button.querySelector("span").textContent = "Running actors…";
  message.textContent = "";
  try {
    const response = await fetch("/api/discover", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        phrase: document.querySelector("#phrase").value.trim(),
        ranking_criteria: document.querySelector("#ranking-criteria").value.trim(),
        posts,
        max_comments_per_post: Number(document.querySelector("#max-comments").value),
        search_profiles: document.querySelector("#search-profiles").checked,
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Discovery failed.");
    renderResults(data);
  } catch (error) {
    message.textContent = error.message || "Could not complete discovery.";
  } finally {
    button.disabled = false;
    button.querySelector("span").textContent = "Run discovery";
  }
});

function downloadFile(filename, content, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type }));
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

document.querySelector("#export-json").addEventListener("click", () => {
  if (latestResults) downloadFile("school-influencer-discovery.json", JSON.stringify(latestResults, null, 2), "application/json");
});
document.querySelector("#export-csv").addEventListener("click", () => {
  if (!latestResults) return;
  const columns = ["name", "profile_url", "role", "organisation", "location", "relevance_score", "explanation", "post_urls"];
  const quote = (value) => `"${String(value ?? "").replaceAll('"', '""')}"`;
  const lines = [columns.join(",")];
  for (const person of latestResults.commenters) {
    lines.push(columns.map((key) => quote(key === "post_urls" ? person.post_urls.join(" | ") : person[key])).join(","));
  }
  downloadFile("school-influencer-commenters.csv", lines.join("\r\n"), "text/csv;charset=utf-8");
});

document.querySelector("#add-post").addEventListener("click", addPostRow);
addPostRow();
