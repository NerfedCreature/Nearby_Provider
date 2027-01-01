// "Add a provider": after a thana is chosen, ask which part they are based in
// and which other places they serve.
// Loaded after search.js, which runs the location boxes and defines "form".
const questions = document.getElementById("area-questions");
const baseField = document.getElementById("base-area");
const baseList = baseField.querySelector(".places");
const nearGroup = document.getElementById("near-group");
const nearList = document.getElementById("near-areas");
const farList = document.getElementById("far-areas");
let shownThana = form.querySelector("input[name=thana]:checked")?.value;

function choice(type, name, value, text) {
  const label = document.createElement("label");
  label.className = "place";
  const input = document.createElement("input");
  input.type = type;
  input.name = name;
  input.value = value;
  const span = document.createElement("span");
  span.textContent = text;
  label.append(input, span);
  return label;
}

const nameOf = (input) => input.nextElementSibling.textContent;

async function showAreas() {
  const thana = form.querySelector("input[name=thana]:checked");
  if (thana?.value === shownThana) return;
  shownThana = thana?.value;
  questions.hidden = true;
  [baseList, nearList, farList].forEach((list) => list.replaceChildren());
  if (!thana) return;

  const response = await fetch(`${form.dataset.areasUrl}?parent=${thana.value}`);
  const { areas } = await response.json();
  if (thana.value !== shownThana) return; // the choice changed while loading

  // Most thanas have no smaller areas in our list
  baseField.hidden = nearGroup.hidden = areas.length === 0;
  if (areas.length) {
    baseList.append(...areas.map((area) => choice("radio", "base_area", area.id, area.name)));
    nearList.append(
      choice("checkbox", "service_areas", "whole", `Whole of ${nameOf(thana)}`),
      ...areas.map((area) => choice("checkbox", "service_areas", area.id, area.name)),
    );
  }
  // The other thanas are already in the thana box
  const others = [...form.querySelectorAll("input[name=thana]")].filter((input) => input !== thana);
  farList.append(...others.map((input) => choice("checkbox", "service_areas", input.value, nameOf(input))));

  form.querySelectorAll(".thana-name").forEach((span) => { span.textContent = nameOf(thana); });
  const district = form.querySelector("input[name=district]:checked");
  document.getElementById("district-name").textContent = nameOf(district);
  questions.hidden = false;
}

const pickersBox = form.querySelector(".pickers");
pickersBox.addEventListener("input", showAreas);
pickersBox.addEventListener("change", showAreas);

// The base is always served, so do not offer it again under "Where else"
function hideBase() {
  const base = baseList.querySelector("input:checked")?.value;
  nearList.querySelectorAll("input").forEach((input) => {
    input.parentElement.hidden = input.value === base;
    if (input.value === base) input.checked = false;
  });
}
baseList.addEventListener("change", hideBase);
hideBase();

// "Whole of ..." and single areas of the same thana exclude each other
nearList.addEventListener("change", (event) => {
  if (!event.target.checked) return;
  const isWhole = event.target.value === "whole";
  nearList.querySelectorAll("input").forEach((input) => {
    if ((input.value === "whole") !== isWhole) input.checked = false;
  });
});
