const form = document.querySelector("#chat-form");
const question = document.querySelector("#question");
const messages = document.querySelector("#messages");
const askButton = form.querySelector("button");
const suggestions = document.querySelectorAll("[data-question]");
const geminiStatus = document.querySelector("#gemini-status");

async function checkGemini() {
  try {
    const response = await fetch(geminiStatus.dataset.url, { cache: "no-store" });
    if (!response.ok) throw new Error("Gemini status unavailable");
    const status = await response.json();
    geminiStatus.textContent = status.message;
    geminiStatus.classList.toggle("active", status.active);
  } catch {
    geminiStatus.textContent = "Couldn’t check Gemini. Refresh the page to try again.";
  }
}

if (geminiStatus) checkGemini();

function message(text, type = "") {
  const paragraph = document.createElement("p");
  paragraph.className = "message " + type;
  paragraph.textContent = text;
  messages.append(paragraph);
  messages.scrollTop = messages.scrollHeight;
  return paragraph;
}

for (const button of suggestions) {
  button.addEventListener("click", () => {
    question.value = button.dataset.question;
    form.requestSubmit();
  });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = question.value.trim();
  if (!text || askButton.disabled) return;

  message(text, "visitor");
  question.value = "";
  askButton.disabled = true;
  for (const button of suggestions) button.disabled = true;
  const reply = message("Checking the sample program guide…");
  try {
    const response = await fetch(form.dataset.url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": form.dataset.csrf,
      },
      body: JSON.stringify({ question: text }),
    });
    const data = await response.json();
    reply.textContent = data.answer;
    if (!response.ok) reply.classList.add("chat-error");
    if (data.sources.length) {
      const sources = document.createElement("small");
      sources.textContent = "Sources consulted: " + data.sources.join(" · ");
      reply.append(sources);
    }
  } catch {
    reply.textContent = "The assistant couldn’t respond. Reload the page and try again.";
    reply.classList.add("chat-error");
  } finally {
    askButton.disabled = false;
    for (const button of suggestions) button.disabled = false;
    messages.scrollTop = messages.scrollHeight;
  }
});
