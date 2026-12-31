// Open the login box on top of the page instead of going to /login/
const loginDialog = document.getElementById("login-dialog");

if (loginDialog) {
  for (const link of document.querySelectorAll("[data-login]")) {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      loginDialog.showModal();
    });
  }

  loginDialog.querySelector(".login-close").addEventListener("click", () => loginDialog.close());

  // Pressing the dark area around the box also closes it
  loginDialog.addEventListener("mousedown", (event) => {
    const box = loginDialog.getBoundingClientRect();
    const inside = event.clientX >= box.left && event.clientX <= box.right &&
                   event.clientY >= box.top && event.clientY <= box.bottom;
    if (event.target === loginDialog && !inside) loginDialog.close();
  });
}
