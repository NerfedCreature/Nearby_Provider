// Three location boxes: division, then district, then thana.
// Each box opens a list, filters it while typing and closes after a choice.
// Without JavaScript the lists stay open and sending the form reloads the page to fill the next one.
// Used on the search page and on "Add a provider".
const form = document.querySelector("form[data-areas-url]");
const pickers = [...form.querySelectorAll(".picker")];

function setOpen(picker, open) {
  picker.classList.toggle("open", open);
  picker.querySelector(".options").hidden = !open;
  picker.querySelector("input[type=text]").setAttribute("aria-expanded", open);
}

function filter(picker, typed) {
  const wanted = typed.trim().toLowerCase();
  picker.querySelectorAll(".place").forEach((place) => {
    place.hidden = !place.textContent.trim().toLowerCase().includes(wanted);
  });
}

// Empties and disables every box after this one.
function resetAfter(picker) {
  pickers.slice(pickers.indexOf(picker) + 1).forEach((later) => {
    setOpen(later, false);
    later.querySelector(".places").replaceChildren();
    later.querySelector("legend").textContent = "";
    const text = later.querySelector("input[type=text]");
    text.value = "";
    text.disabled = true;
  });
}

function place(name, area) {
  const label = document.createElement("label");
  label.className = "place";
  const radio = document.createElement("input");
  radio.type = "radio";
  radio.name = name;
  radio.value = area.id;
  const span = document.createElement("span");
  span.textContent = area.name;
  label.append(radio, span);
  return label;
}

// Fills the box after this one with the areas inside the chosen one.
async function fillNext(picker, radio) {
  resetAfter(picker);
  const next = pickers[pickers.indexOf(picker) + 1];
  if (!next) return;

  const response = await fetch(`${form.dataset.areasUrl}?parent=${radio.value}`);
  const data = await response.json();
  if (!radio.checked) return; // the choice changed while loading

  const name = radio.nextElementSibling.textContent;
  next.querySelector("legend").textContent = next.dataset.heading.replace("%s", name);
  next.querySelector(".places").replaceChildren(...data.areas.map((area) => place(next.dataset.name, area)));
  next.querySelector("input[type=text]").disabled = false;
}

pickers.forEach((picker) => {
  const text = picker.querySelector("input[type=text]");
  const options = picker.querySelector(".options");

  setOpen(picker, false);

  const open = () => {
    pickers.forEach((other) => setOpen(other, other === picker));
  };
  text.addEventListener("focus", open);
  text.addEventListener("click", open);

  text.addEventListener("input", () => {
    // Typed text no longer matches the earlier choice, so forget that choice.
    const checked = options.querySelector("input:checked");
    if (checked) checked.checked = false;
    resetAfter(picker);
    filter(picker, text.value);
    open();
  });

  // Enter picks the first match instead of sending the form.
  text.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const first = options.querySelector(".place:not([hidden]) input");
    if (!first) return;
    first.checked = true;
    first.dispatchEvent(new Event("change", { bubbles: true }));
    filter(picker, "");
    setOpen(picker, false);
  });

  options.addEventListener("change", (event) => {
    text.value = event.target.nextElementSibling.textContent;
    fillNext(picker, event.target);
  });

  // A mouse or touch choice closes the list. Arrow keys (detail 0) keep it open.
  options.addEventListener("click", (event) => {
    if (event.target.matches("input") && event.detail > 0) {
      filter(picker, "");
      setOpen(picker, false);
    }
  });

  picker.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setOpen(picker, false);
  });

  picker.addEventListener("focusout", (event) => {
    if (event.relatedTarget && !picker.contains(event.relatedTarget)) setOpen(picker, false);
  });
});

document.addEventListener("click", (event) => {
  pickers.forEach((picker) => {
    if (!picker.contains(event.target)) setOpen(picker, false);
  });
});
