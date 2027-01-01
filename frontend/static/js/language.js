// Slide between English and Bangla. Choosing a language does not translate anything yet.
const languageButtons = document.querySelectorAll(".language button");

for (const button of languageButtons) {
  button.addEventListener("click", () => {
    for (const other of languageButtons) other.setAttribute("aria-pressed", other === button);
  });
}
