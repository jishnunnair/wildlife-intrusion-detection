(() => {
  const template = document.querySelector("#notice-template");
  const dialog = document.querySelector("#confirm-action");
  const pending = new WeakSet();
  const focusTargets = new WeakMap();
  const labels = { success: "Success", error: "Error", warning: "Warning", info: "Information" };

  function show(container, kind, message, trigger) {
    container.querySelector(":scope > .notice")?.remove();
    const notice = template.content.firstElementChild.cloneNode(true);
    notice.dataset.kind = kind;
    notice.querySelector("[role]").setAttribute("role", kind === "error" ? "alert" : "status");
    notice.querySelector("strong").textContent = labels[kind];
    notice.querySelector("span").textContent = message;
    notice.querySelector("button").hidden = false;
    container.append(notice);
    if (trigger) focusTargets.set(notice, trigger);
    notice.focus();
    return notice;
  }

  function confirm(message, action) {
    if (dialog.open) return Promise.resolve(false);
    dialog.querySelector("p").textContent = message;
    dialog.querySelector(".confirm-button").textContent = action;
    dialog.returnValue = "";
    return new Promise(resolve => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
      dialog.showModal();
    });
  }

  window.WildGuardFeedback = { show, confirm };
  document.addEventListener("DOMContentLoaded", () => {
    for (const button of document.querySelectorAll("[data-dismiss-notice]")) button.hidden = false;
  });

  document.addEventListener("click", event => {
    const close = event.target.closest("[data-dismiss-notice]");
    if (close) {
      const notice = close.closest(".notice");
      const target = focusTargets.get(notice) || document.querySelector("main");
      notice.remove();
      target.focus();
      return;
    }
    const link = event.target.closest("a[data-delete-id]");
    if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      event.preventDefault();
      submit(link.closest("form"), link);
    }
  });

  document.addEventListener("submit", event => {
    const form = event.target;
    if (form.getAttribute("method")?.toLowerCase() !== "post") return;
    if (new URL(form.getAttribute("action") || location.href, document.baseURI).origin !== location.origin) return;
    event.preventDefault();
    submit(form, event.submitter);
  });

  async function submit(form, trigger) {
    if (pending.has(form)) return;
    pending.add(form);
    const progress = form.querySelector("#admission-status");
    let navigating = false;
    try {
      let data;
      if (trigger?.matches("[data-delete-id]")) {
        const id = trigger.dataset.deleteId;
        data = new URLSearchParams({ action: "delete", id, confirm_id: id, csrf: form.elements.csrf.value });
      } else {
        const fields = new FormData(form, trigger || undefined);
        data = form.enctype === "multipart/form-data" ? fields : new URLSearchParams(fields);
      }
      if (trigger?.dataset.confirm && !await confirm(trigger.dataset.confirm, trigger.textContent.trim())) return;
      form.setAttribute("aria-busy", "true");
      if (progress) progress.hidden = false;
      const response = await fetch(form.getAttribute("action") || location.href, {
        method: "POST", body: data, headers: { Accept: "application/json" }, redirect: "error"
      });
      const result = await response.json();
      if (!response.ok) {
        const notice = show(form, "error", result.error.message, trigger);
        if (result.error.code === "AUTH_REQUIRED") {
          const link = document.createElement("a");
          link.href = "/login";
          link.textContent = "Sign in";
          notice.querySelector("[role]").append(" ", link);
        }
        return;
      }
      const destination = new URL(result.location, location.origin);
      if (!result.location || destination.origin !== location.origin) throw new Error();
      location.assign(destination);
      navigating = true;
    } catch {
      show(form, "warning", "The station response could not be confirmed. Check the current records before submitting again.", trigger);
    } finally {
      if (!navigating) {
        pending.delete(form);
        form.removeAttribute("aria-busy");
        if (progress) progress.hidden = true;
      }
    }
  }

  window.addEventListener("pageshow", () => {
    for (const form of document.querySelectorAll("form[aria-busy]")) {
      pending.delete(form);
      form.removeAttribute("aria-busy");
      const progress = form.querySelector("#admission-status");
      if (progress) progress.hidden = true;
    }
  });
})();
