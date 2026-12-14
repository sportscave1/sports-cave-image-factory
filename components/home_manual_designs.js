// Loaded inside the Home panel. User content only enters text/value properties.
function manualDesigns(root) {
  const endpoint = "/ops/home/manual-designs";
  const list = root.querySelector(".sc-manual-list");
  const message = root.querySelector("[role=status]");
  const reload = root.querySelector("button");
  let busy = false;

  async function request(body) {
    const response = await fetch(endpoint, {
      credentials:"same-origin", cache:"no-store", signal:AbortSignal.timeout(20000),
      ...(body && {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)})
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Unable to confirm. Reload Home.");
    return result;
  }

  async function run(operation) {
    if (busy) return;
    busy = true;
    root.setAttribute("aria-busy", "true");
    root.querySelectorAll("button").forEach(button => button.disabled = true);
    try {
      await operation();
    } catch (error) {
      message.textContent = error.name === "Error" ? error.message :
        "Outcome unknown. Reload Home to check before retrying.";
      reload.hidden = false;
    } finally {
      busy = false;
      root.removeAttribute("aria-busy");
      root.querySelectorAll("button").forEach(button => button.disabled = false);
    }
  }

  // Reconcile server order after concurrent appends. Preserve other open forms
  // with their original revisions so stale saves still produce a conflict.
  function render(drafts, savedId) {
    const existing = new Map([...list.children].map(row => [row.dataset.id, row]));
    const rows = drafts.map(draft => {
      const old = existing.get(draft.id);
      if (old && draft.id !== savedId &&
          (old.dataset.revision === String(draft.revision) || !old.querySelector("form").hidden)) return old;
      return article(draft);
    });
    list.replaceChildren(...rows, existing.get(undefined) || article());
    [...list.children].forEach((row, i) => {
      row.querySelector("summary span").textContent = (i + 5) + ". " + row.dataset.label;
    });
  }

  function article(draft) {
    const row = document.createElement("article");
    row.className = "sc-brief-row";
    if (draft) {
      row.dataset.id = draft.id;
      row.dataset.revision = draft.revision;
    }
    row.dataset.label = draft ? draft.title + " (" + draft.market + ")" : "+ New";
    row.innerHTML = `<details><summary><span></span></summary>
      <div class="sc-brief-body">
        <div class="sc-brief-copy"><p></p><p></p><button type="button">Edit</button></div>
        <form>
          <label>Design / subject title<input name="title" maxlength="160" required></label>
          <label>Moment or hook<input name="hook" maxlength="400" required></label>
          <label>Market<select name="market" required><option>Australia</option><option>USA</option><option>Canada</option></select></label>
          <label>Details<textarea name="details" rows="5" maxlength="10000" required></textarea></label>
          <button type="submit">Save draft</button> <button type="button">Cancel</button>
        </form>
      </div></details>
      <div class="sc-brief-actions"><button type="button">Add to Queue</button></div>`;
    const details = row.querySelector("details");
    const form = row.querySelector("form");
    const copy = row.querySelector(".sc-brief-copy");
    const actions = row.querySelector(".sc-brief-actions");
    const target = draft && {id:draft.id, revision:draft.revision};
    const requestId = draft ? null : crypto.randomUUID();
    function edit(active) {
      form.hidden = !active;
      copy.hidden = actions.hidden = active;
      if (active && draft) {
        for (const field of ["title", "hook", "market", "details"]) form.elements[field].value = draft[field];
        form.elements.title.focus();
      }
    }
    edit(!draft);
    if (draft) {
      copy.children[0].textContent = "Moment or hook: " + draft.hook;
      copy.children[1].textContent = draft.details;
      copy.querySelector("button").onclick = () => edit(true);
      actions.querySelector("button").onclick = () => run(async () => {
        message.textContent = "Checking Design Studio acceptance…";
        const result = await request({action:"enqueue", ...target});
        if (result.job_id !== draft.id || typeof result.added !== "boolean") throw Error("Queue unconfirmed. Reload Home.");
        const index = [...list.children].indexOf(row);
        render(result.drafts);
        (list.children[index] || list.lastElementChild).querySelector("summary").focus();
        message.textContent = (result.added ? "Added to Design Studio" : "Already accepted") + " · " + result.stage;
      });
    }
    form.querySelector('[type=button]').onclick = () => {
      if (draft) edit(false);
      else { form.reset(); details.open = false; }
      row.querySelector("summary").focus();
    };
    form.onsubmit = event => {
      event.preventDefault();
      run(async () => {
        message.textContent = "Saving draft…";
        const payload = draft ? {action:"update", ...target} : {action:"create", request_id:requestId};
        const result = await request({...payload, ...Object.fromEntries(new FormData(form))});
        if (!result.draft?.id || result.queued !== false) throw Error("Save unconfirmed. Reload Home.");
        if (!draft) row.remove();
        render(result.drafts, result.draft.id);
        list.querySelector('[data-id="' + result.draft.id + '"] summary').focus();
        message.textContent = "Draft saved.";
      });
    };
    return row;
  }

  reload.onclick = () => location.reload();
  run(async () => {
    const result = await request();
    render(result.drafts);
    message.textContent = "";
  });
}
manualDesigns(panel.querySelector(".sc-manual"));
