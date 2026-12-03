for (const input of document.querySelectorAll('input[type="password"]')) {
  const label = input.labels?.[0]?.textContent?.trim().replace(/:$/, "") || "Пароль";
  const container = document.createElement("div");
  const button = document.createElement("button");
  container.className = "password-control";
  button.type = "button";
  button.className = "password-toggle";
  const action = "Показать пароль (" + label + ")";
  button.setAttribute("aria-label", action);
  button.setAttribute("aria-pressed", "false");
  button.title = action;
  button.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12Z"/><circle cx="12" cy="12" r="2.8"/><path class="eye-slash" d="M3 3l18 18"/></svg>';
  input.before(container);
  container.append(input, button);
  button.addEventListener("click", () => {
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
    const nextAction = visible ? "Скрыть пароль (" + label + ")" : action;
    button.setAttribute("aria-label", nextAction);
    button.title = nextAction;
  });
}

document.addEventListener("submit", (event) => {
  const prompt = event.submitter?.dataset.accountConfirm;
  if (prompt && !window.confirm(prompt)) event.preventDefault();
});
