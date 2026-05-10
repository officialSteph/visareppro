/**
 * Country autocomplete — called from index.html after the countries array is injected.
 * Keyboard nav: ArrowUp/Down, Enter, Escape.
 */
function initAutocomplete(countries) {
  setupField("passportInput",     "passportSlug",     "passportList",     countries);
  setupField("destinationInput",  "destinationSlug",  "destinationList",  countries);

  const form = document.getElementById("searchForm");
  if (!form) return;

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    const pSlug = document.getElementById("passportSlug").value;
    const dSlug = document.getElementById("destinationSlug").value;
    const err   = document.getElementById("formError");

    if (!pSlug || !dSlug) {
      err.classList.remove("hidden");
      return;
    }
    err.classList.add("hidden");
    window.location.href = "/visa/" + pSlug + "/" + dSlug;
  });
}

function setupField(inputId, hiddenId, listId, countries) {
  const input  = document.getElementById(inputId);
  const hidden = document.getElementById(hiddenId);
  const list   = document.getElementById(listId);
  if (!input || !hidden || !list) return;

  let activeIdx = -1;

  input.addEventListener("input", function () {
    const q = this.value.trim().toLowerCase();
    hidden.value = "";
    if (!q) { closeList(); return; }

    const matches = countries.filter(c => c.name.toLowerCase().includes(q)).slice(0, 8);
    if (!matches.length) { closeList(); return; }

    list.innerHTML = "";
    activeIdx = -1;

    matches.forEach(function (c) {
      const li = document.createElement("li");
      li.setAttribute("role", "option");
      li.dataset.slug = c.slug;
      li.dataset.name = c.name;
      li.innerHTML = `<span style="font-size:1.1rem">${flagEmoji(c.code)}</span> ${c.name}`;
      li.addEventListener("mousedown", function (ev) {
        ev.preventDefault();
        selectItem(input, hidden, list, c.name, c.slug);
      });
      list.appendChild(li);
    });
    list.classList.add("open");
  });

  input.addEventListener("keydown", function (e) {
    const items = list.querySelectorAll("li");
    if (!items.length) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      activeIdx = Math.min(activeIdx + 1, items.length - 1);
      updateActive(items);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      activeIdx = Math.max(activeIdx - 1, 0);
      updateActive(items);
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIdx >= 0 && items[activeIdx]) {
        const li = items[activeIdx];
        selectItem(input, hidden, list, li.dataset.name, li.dataset.slug);
      }
    } else if (e.key === "Escape") {
      closeList();
    }
  });

  input.addEventListener("blur", () => setTimeout(closeList, 180));

  function updateActive(items) {
    items.forEach((li, i) => li.classList.toggle("active", i === activeIdx));
  }
  function closeList() {
    list.classList.remove("open");
    list.innerHTML = "";
    activeIdx = -1;
  }
  function selectItem(inp, hid, lst, name, slug) {
    inp.value  = name;
    hid.value  = slug;
    lst.classList.remove("open");
    lst.innerHTML = "";
    activeIdx = -1;
  }
}

/** Generate a flag emoji from a 2-letter ISO country code. */
function flagEmoji(code) {
  if (!code || code.length !== 2) return "";
  return Array.from(code.toUpperCase())
    .map(c => String.fromCodePoint(0x1F1E6 + c.charCodeAt(0) - 65))
    .join("");
}
